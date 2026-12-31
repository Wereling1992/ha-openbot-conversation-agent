"""Conversation entity backed by an OpenBot MCP agent."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import uuid4

from homeassistant.components.conversation import ConversationEntity, ConversationInput
from homeassistant.components.conversation.chat_log import ChatLog
from homeassistant.components.conversation.const import ConversationEntityFeature
from homeassistant.components.conversation.models import ConversationResult
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.intent import IntentResponse

from . import OpenBotRuntime
from .announce import DeferredPoll, resolve_satellite_id
from .client import MCPAuthError, MCPError, MCPToolError
from .const import (
    CONF_AGENT_ID,
    CONF_FALLBACK_SATELLITE,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    DEFAULT_GRACE_PERIOD,
    DEFAULT_HOLDING_PHRASE,
    DEFAULT_LANGUAGE,
    DOMAIN,
    NO_SATELLITE_BUDGET_SECONDS,
    POLL_INTERVAL,
    SPEECH_AUTH_ERROR,
    SPEECH_EMPTY_REPLY,
    SPEECH_NO_SATELLITE_TIMEOUT,
    SPEECH_OUTCOME_UNKNOWN,
    SPEECH_UNKNOWN_ERROR,
    WAIT_FOR_TASK_SECONDS,
)
from .speech import speech_for_error, speech_for_result

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the single conversation entity for a config entry."""
    runtime: OpenBotRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OpenBotConversationEntity(entry, runtime)])


class OpenBotConversationEntity(ConversationEntity):
    """One conversation entity per config entry (one OpenBot agent)."""

    _attr_has_entity_name = False
    _attr_supports_streaming = False
    _attr_supported_features = ConversationEntityFeature(0)

    def __init__(self, entry: ConfigEntry, runtime: OpenBotRuntime) -> None:
        """Initialise the entity from its config entry."""
        self._entry = entry
        self._runtime = runtime
        self._attr_name = f"{DOMAIN}_{entry.title}"
        self._attr_unique_id = entry.entry_id

    @property
    def supported_languages(self) -> list[str] | str:
        """Return all languages (MATCH_ALL)."""
        return MATCH_ALL

    def _option(self, key: str, default: Any = None) -> Any:
        """Return options value, falling back to config entry data."""
        return self._entry.options.get(key, self._entry.data.get(key, default))

    def _grace_period(self) -> float:
        """Seconds to wait for an answer before deferring to the background."""
        return float(self._option(CONF_GRACE_PERIOD, DEFAULT_GRACE_PERIOD))

    def _holding_phrase(self) -> str:
        """Phrase spoken while the task keeps running in the background."""
        return str(self._option(CONF_HOLDING_PHRASE) or "").strip() or DEFAULT_HOLDING_PHRASE

    async def _async_handle_message(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Send the sentence to OpenBot and return the spoken reply."""
        language = user_input.language or DEFAULT_LANGUAGE
        conversation_id = user_input.conversation_id or uuid4().hex
        try:
            speech = await self._async_answer(conversation_id, user_input)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error while handling an OpenBot message")
            speech = SPEECH_UNKNOWN_ERROR
        response = IntentResponse(language=language)
        response.async_set_speech(speech)
        return ConversationResult(
            response=response,
            conversation_id=conversation_id,
            continue_conversation=False,
        )

    async def _async_answer(self, conversation_id: str, user_input: ConversationInput) -> str:
        """Start or continue the OpenBot task for this conversation."""
        client = self._runtime.client
        store = self._runtime.store
        record = store.get(conversation_id)
        request_id = uuid4().hex
        text = user_input.text

        try:
            if record is not None:
                try:
                    reply = await client.async_send_task_message(record.task_ref, text, request_id)
                except MCPToolError as err:
                    if err.code == "not_found":
                        # taskRef expired or closed in OpenBot: start fresh work.
                        store.async_remove(conversation_id)
                        record = None
                        reply = await client.async_start_task(
                            self._option(CONF_AGENT_ID), text, request_id
                        )
                    elif err.code == "outcome_unknown":
                        return await self._async_outcome_unknown(record.receipt, user_input)
                    else:
                        raise
            else:
                reply = await client.async_start_task(self._option(CONF_AGENT_ID), text, request_id)
        except MCPError as err:
            _LOGGER.warning("OpenBot message failed: %s", err)
            return speech_for_error(err)

        task_ref = reply.get("taskRef")
        receipt = reply.get("receipt")
        if (
            not isinstance(task_ref, str)
            or not task_ref
            or not isinstance(receipt, str)
            or not receipt
        ):
            _LOGGER.warning("OpenBot reply is missing taskRef or receipt")
            return SPEECH_EMPTY_REPLY

        store.async_set(
            conversation_id,
            task_ref,
            receipt,
            entry_id=self._entry.entry_id,
        )
        return await self._async_wait_for_answer(receipt, user_input)

    async def _async_outcome_unknown(
        self, previous_receipt: str, user_input: ConversationInput
    ) -> str:
        """Check the previous receipt before deciding what to do (PLAN 9)."""
        try:
            result = await self._runtime.client.async_get_task_result(previous_receipt)
        except MCPError as err:
            _LOGGER.warning("OpenBot get_task_result failed: %s", err)
            return speech_for_error(err)
        if speech_for_result(result) is None:
            return await self._async_wait_for_answer(previous_receipt, user_input)
        return SPEECH_OUTCOME_UNKNOWN

    async def _async_wait_for_answer(
        self, receipt: str, user_input: ConversationInput | None = None
    ) -> str:
        """Wait up to the grace period, then defer to background polling (PLAN 11)."""
        grace = self._grace_period()
        wait_task = asyncio.ensure_future(
            self._runtime.client.async_wait_for_task(receipt, WAIT_FOR_TASK_SECONDS)
        )
        done, _ = await asyncio.wait({wait_task}, timeout=grace)

        result: dict[str, Any] | None = None
        if done:
            try:
                result = wait_task.result()
            except MCPError as err:
                _LOGGER.warning("OpenBot wait_for_task failed: %s", err)
                return speech_for_error(err)
            speech = speech_for_result(result)
            if speech is not None:
                return speech
            _LOGGER.info("OpenBot task still running after wait_for_task; deferring")

        # Grace period elapsed (or wait_for_task returned "still running").
        satellite_id = resolve_satellite_id(
            self.hass,
            user_input.satellite_id if user_input else None,
            user_input.device_id if user_input else None,
            self._option(CONF_FALLBACK_SATELLITE) or None,
        )
        if satellite_id is None:
            # No assist_satellite can announce (phone app / web Assist, Amendment A):
            # do not defer or say a holding phrase; poll inline until the answer is ready.
            if not done:
                wait_task.cancel()
            _LOGGER.info("No assist_satellite available; polling inline for the answer")
            return await self._async_poll_until_answer(receipt)

        # A satellite exists: hand the pending wait to the background job and say
        # the holding phrase (original deferred path, unchanged).
        if not self._defer(receipt, user_input, None if done else wait_task):
            if not done:
                wait_task.cancel()
            return self._holding_phrase()
        return self._holding_phrase()

    async def _async_poll_until_answer(self, receipt: str) -> str:
        """Poll get_task_result inline when no satellite can announce (Amendment A)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + NO_SATELLITE_BUDGET_SECONDS
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                _LOGGER.warning("OpenBot task %s not finished after inline budget", receipt)
                return SPEECH_NO_SATELLITE_TIMEOUT
            await asyncio.sleep(min(POLL_INTERVAL, remaining))
            if loop.time() >= deadline:
                _LOGGER.warning("OpenBot task %s not finished after inline budget", receipt)
                return SPEECH_NO_SATELLITE_TIMEOUT
            try:
                result = await self._runtime.client.async_get_task_result(receipt)
            except MCPAuthError as err:
                _LOGGER.warning("OpenBot get_task_result auth failed: %s", err)
                return SPEECH_AUTH_ERROR
            except MCPToolError as err:
                if err.code in ("access_denied", "not_found"):
                    _LOGGER.warning("OpenBot get_task_result failed: %s", err)
                    return speech_for_error(err)
                _LOGGER.warning("OpenBot get_task_result failed while polling: %s", err)
                continue
            except MCPError as err:
                _LOGGER.warning("OpenBot get_task_result failed while polling: %s", err)
                continue
            speech = speech_for_result(result)
            if speech is not None:
                return speech

    def _defer(
        self,
        receipt: str,
        user_input: ConversationInput | None,
        pending_wait: asyncio.Future[dict[str, Any]] | None,
    ) -> bool:
        """Start the single per-entry background poll for a deferred answer."""
        satellite_id = resolve_satellite_id(
            self.hass,
            user_input.satellite_id if user_input else None,
            user_input.device_id if user_input else None,
            self._option(CONF_FALLBACK_SATELLITE) or None,
        )
        if satellite_id is None:
            _LOGGER.warning("No assist_satellite available; cannot defer and announce")
            return False
        runtime = self._runtime
        if runtime.defer_task is not None and not runtime.defer_task.done():
            # D6: at most one deferred job per entry; the newest turn wins.
            runtime.defer_task.cancel()
        job = DeferredPoll(
            self.hass,
            runtime.client,
            receipt,
            satellite_id,
            pending_wait=pending_wait,
        )
        runtime.defer_task = self.hass.async_create_background_task(
            job.async_run(), f"{DOMAIN}_deferred_poll"
        )
        return True
