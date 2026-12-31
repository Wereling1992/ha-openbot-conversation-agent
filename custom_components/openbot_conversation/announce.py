"""Background polling and assist_satellite.announce for deferred answers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .client import MCPAuthError, MCPError, MCPToolError, OpenBotMCPClient
from .const import (
    ASSIST_SATELLITE_DOMAIN,
    POLL_BUDGET_SECONDS,
    POLL_INTERVAL,
    SERVICE_ANNOUNCE,
)
from .speech import speech_for_error, speech_for_result, speech_text, timeout_speech

_LOGGER = logging.getLogger(__name__)


def resolve_satellite_id(
    hass: HomeAssistant,
    satellite_id: str | None,
    device_id: str | None,
    fallback_satellite: str | None = None,
) -> str | None:
    """Pick where to announce: satellite_id -> device's satellite -> options fallback."""
    if satellite_id:
        return satellite_id
    if device_id:
        registry = er.async_get(hass)
        for entry in er.async_entries_for_device(registry, device_id):
            if entry.domain == ASSIST_SATELLITE_DOMAIN and not entry.disabled:
                return entry.entity_id
    return fallback_satellite or None


async def async_announce(hass: HomeAssistant, satellite_id: str | None, message: str) -> bool:
    """Speak a message through assist_satellite.announce; never raise."""
    if not satellite_id:
        _LOGGER.warning("OpenBot answer is ready but there is no assist_satellite to announce on")
        return False
    try:
        await hass.services.async_call(
            ASSIST_SATELLITE_DOMAIN,
            SERVICE_ANNOUNCE,
            {ATTR_ENTITY_ID: satellite_id, "message": message},
            blocking=True,
        )
    except (HomeAssistantError, vol.Invalid) as err:
        _LOGGER.warning("assist_satellite.announce failed for %s: %s", satellite_id, err)
        return False
    return True


class DeferredPoll:
    """Poll get_task_result in the background until the answer is final.

    The in-flight wait_for_task (if any) is reused first, so a task that
    finishes shortly after the grace period is announced without extra calls.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: OpenBotMCPClient,
        receipt: str,
        satellite_id: str,
        *,
        pending_wait: asyncio.Future[dict[str, Any]] | None = None,
        interval: float | None = None,
        budget: float | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        clock: Callable[[], float] | None = None,
        language: str | None = None,
        on_result: Callable[[str], Any] | None = None,
    ) -> None:
        """Initialise the job; nothing runs until async_run is scheduled."""
        self._hass = hass
        self._client = client
        self._receipt = receipt
        self._satellite_id = satellite_id
        self._language = language
        self._on_result = on_result
        self._pending_wait = pending_wait
        if pending_wait is not None:
            pending_wait.add_done_callback(_consume_exception)
        self._interval = POLL_INTERVAL if interval is None else interval
        self._budget = POLL_BUDGET_SECONDS if budget is None else budget
        self._sleep = sleep
        self._clock = clock or (lambda: asyncio.get_running_loop().time())

    async def async_run(self) -> None:
        """Find the final answer (or give up at the budget) and announce it."""
        try:
            speech = await self._async_find_answer()
            if speech is None:
                _LOGGER.warning(
                    "OpenBot task %s not finished after %ss; announcing timeout",
                    self._receipt,
                    self._budget,
                )
                speech = timeout_speech(self._language)
            await async_announce(self._hass, self._satellite_id, speech)
            if self._on_result is not None:
                self._on_result(speech)
        finally:
            pending = self._pending_wait
            self._pending_wait = None
            if pending is not None and not pending.done():
                pending.cancel()

    async def _async_find_answer(self) -> str | None:
        """Return the final speech, or None when the poll budget is spent."""
        deadline = self._clock() + self._budget
        pending = self._pending_wait
        if pending is not None:
            try:
                result = await pending
            except MCPError as err:
                _LOGGER.warning("OpenBot wait_for_task failed in background: %s", err)
            else:
                self._pending_wait = None
                speech = speech_for_result(result, self._language)
                if speech is not None:
                    return speech
            self._pending_wait = None
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                return None
            await self._sleep(min(self._interval, remaining))
            try:
                result = await self._client.async_get_task_result(self._receipt)
            except MCPAuthError:
                return speech_text("auth_error", self._language)
            except MCPToolError as err:
                if err.code in ("access_denied", "not_found"):
                    return speech_for_error(err, self._language)
                _LOGGER.warning("OpenBot get_task_result failed: %s", err)
                continue
            except MCPError as err:
                _LOGGER.warning("OpenBot get_task_result failed: %s", err)
                continue
            speech = speech_for_result(result, self._language)
            if speech is not None:
                return speech


def _consume_exception(task: asyncio.Future[Any]) -> None:
    """Mark a finished task's exception as retrieved to avoid asyncio warnings."""
    if not task.cancelled():
        with contextlib.suppress(BaseException):
            task.exception()
