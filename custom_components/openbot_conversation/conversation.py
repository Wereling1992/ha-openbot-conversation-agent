"""Conversation entity backed by an OpenBot MCP agent."""

from __future__ import annotations

import logging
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
from .client import (
    MCPAuthError,
    MCPConnectionError,
    MCPEmptyReplyError,
    MCPError,
    MCPRateLimitError,
    MCPToolError,
    MCPUnavailableError,
)
from .const import (
    CONF_AGENT_ID,
    CONF_HOLDING_PHRASE,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
    FAILED_STATES,
    RUNNING_STATES,
    SPEECH_ACCESS_DENIED,
    SPEECH_AUTH_ERROR,
    SPEECH_BUDGET,
    SPEECH_BUSY,
    SPEECH_CONNECTION_ERROR,
    SPEECH_EMPTY_REPLY,
    SPEECH_NOT_FOUND,
    SPEECH_OUTCOME_UNKNOWN,
    SPEECH_PROVIDER_UNAVAILABLE,
    SPEECH_RATE_LIMIT,
    SPEECH_TASK_FAILED,
    SPEECH_UNAVAILABLE,
    SPEECH_UNKNOWN_ERROR,
    SPEECH_WAITING_FOR_PERSON,
    STATE_COMPLETED,
    STATE_WAITING_FOR_PERSON,
    WAIT_FOR_TASK_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


def _speech_for_error(err: MCPError) -> str:
    """Map a client error to a spoken reply (PLAN section 12)."""
    if isinstance(err, MCPAuthError):
        return SPEECH_AUTH_ERROR
    if isinstance(err, MCPRateLimitError):
        return SPEECH_RATE_LIMIT
    if isinstance(err, MCPUnavailableError):
        return SPEECH_UNAVAILABLE
    if isinstance(err, MCPEmptyReplyError):
        return SPEECH_EMPTY_REPLY
    if isinstance(err, MCPConnectionError):
        return SPEECH_CONNECTION_ERROR
    if isinstance(err, MCPToolError):
        return {
            "provider_unavailable": SPEECH_PROVIDER_UNAVAILABLE,
            "rate_limited": SPEECH_RATE_LIMIT,
            "concurrency_limited": SPEECH_BUSY,
            "budget_limited": SPEECH_BUDGET,
            "outcome_unknown": SPEECH_OUTCOME_UNKNOWN,
            "waiting_for_person": SPEECH_WAITING_FOR_PERSON,
            "not_found": SPEECH_NOT_FOUND,
            "access_denied": SPEECH_ACCESS_DENIED,
        }.get(err.code, SPEECH_UNKNOWN_ERROR)
    return SPEECH_UNKNOWN_ERROR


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
        self._agent_id: str = entry.data[CONF_AGENT_ID]
        self._holding_phrase: str = entry.data.get(CONF_HOLDING_PHRASE) or DEFAULT_HOLDING_PHRASE
        self._attr_name = f"{DOMAIN}_{entry.title}"
        self._attr_unique_id = entry.entry_id

    @property
    def supported_languages(self) -> list[str] | str:
        """Return all languages (MATCH_ALL)."""
        return MATCH_ALL

    async def _async_handle_message(
        self,
        user_input: ConversationInput,
        chat_log: ChatLog,
    ) -> ConversationResult:
        """Send the sentence to OpenBot and return the spoken reply."""
        language = user_input.language or "zh-HK"
        conversation_id = user_input.conversation_id or uuid4().hex
        try:
            speech = await self._async_answer(conversation_id, user_input.text)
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

    async def _async_answer(self, conversation_id: str, text: str) -> str:
        """Start or continue the OpenBot task for this conversation."""
        client = self._runtime.client
        store = self._runtime.store
        record = store.get(conversation_id)
        request_id = uuid4().hex

        try:
            if record is not None:
                try:
                    reply = await client.async_send_task_message(record.task_ref, text, request_id)
                except MCPToolError as err:
                    if err.code == "not_found":
                        # taskRef expired or closed in OpenBot: start fresh work.
                        store.async_remove(conversation_id)
                        record = None
                        reply = await client.async_start_task(self._agent_id, text, request_id)
                    elif err.code == "outcome_unknown":
                        return await self._async_outcome_unknown(record.receipt)
                    else:
                        raise
            else:
                reply = await client.async_start_task(self._agent_id, text, request_id)
        except MCPError as err:
            _LOGGER.warning("OpenBot message failed: %s", err)
            return _speech_for_error(err)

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
        return await self._async_wait_for_answer(receipt)

    async def _async_outcome_unknown(self, previous_receipt: str) -> str:
        """Check the previous receipt before deciding what to do (PLAN 9)."""
        try:
            result = await self._runtime.client.async_get_task_result(previous_receipt)
        except MCPError as err:
            _LOGGER.warning("OpenBot get_task_result failed: %s", err)
            return _speech_for_error(err)
        if result.get("state") in RUNNING_STATES:
            return await self._async_wait_for_answer(previous_receipt)
        return SPEECH_OUTCOME_UNKNOWN

    async def _async_wait_for_answer(self, receipt: str) -> str:
        """Wait up to 25 seconds for the task result, then answer or hold."""
        try:
            result = await self._runtime.client.async_wait_for_task(receipt, WAIT_FOR_TASK_SECONDS)
        except MCPError as err:
            _LOGGER.warning("OpenBot wait_for_task failed: %s", err)
            return _speech_for_error(err)

        state = result.get("state")
        answer = result.get("answer")
        if state == STATE_COMPLETED:
            if isinstance(answer, str) and answer.strip():
                return answer.strip()
            return SPEECH_EMPTY_REPLY
        if state == STATE_WAITING_FOR_PERSON:
            return SPEECH_WAITING_FOR_PERSON
        if state in FAILED_STATES:
            return SPEECH_TASK_FAILED
        if state in RUNNING_STATES:
            # Phase 3 will defer with a background poll and announce instead.
            _LOGGER.info("OpenBot task still %s after wait; replying holding phrase", state)
            return self._holding_phrase
        _LOGGER.warning("OpenBot returned an unknown task state: %s", state)
        return SPEECH_EMPTY_REPLY
