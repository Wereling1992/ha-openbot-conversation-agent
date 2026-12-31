"""OpenBot Conversation integration setup."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import MCPError, OpenBotMCPClient
from .const import (
    ATTR_ENTRY_ID,
    CONF_API_KEY,
    CONF_MCP_URL,
    DOMAIN,
    SERVICE_CLOSE_TASK,
)
from .session import SessionStore
from .status import OpenBotStatus

PLATFORMS: list[Platform] = [Platform.CONVERSATION, Platform.SENSOR]
SERVICE_SCHEMA = vol.Schema({vol.Required(ATTR_ENTRY_ID): cv.string})


@dataclass(slots=True)
class OpenBotRuntime:
    """Per-entry client, session store and single deferred poll task."""

    client: OpenBotMCPClient
    store: SessionStore
    status: OpenBotStatus
    defer_task: asyncio.Task[None] | None = None


async def _async_cancel_deferred(runtime: OpenBotRuntime) -> None:
    """Stop the background poll job for an entry, if one is running."""
    task = runtime.defer_task
    runtime.defer_task = None
    if task is not None and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        runtime.status.set_idle()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up OpenBot Conversation from a config entry."""
    session = async_get_clientsession(hass)
    client = OpenBotMCPClient(session, entry.data[CONF_MCP_URL], entry.data[CONF_API_KEY])
    store = SessionStore(hass)
    await store.async_load()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = OpenBotRuntime(
        client=client, store=store, status=OpenBotStatus()
    )
    _async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime: OpenBotRuntime = hass.data[DOMAIN].pop(entry.entry_id)
        await _async_cancel_deferred(runtime)
        await runtime.store.async_flush()
        await runtime.client.async_close()
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_CLOSE_TASK)
            hass.data.pop(DOMAIN)
    return unload_ok


def _async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_CLOSE_TASK):
        return

    async def _async_handle_close_task(call: ServiceCall) -> None:
        entry_id = call.data[ATTR_ENTRY_ID]
        runtime: OpenBotRuntime | None = hass.data.get(DOMAIN, {}).get(entry_id)
        if runtime is None:
            raise HomeAssistantError(f"Unknown OpenBot Conversation config entry: {entry_id}")
        sessions = runtime.store.sessions_for_entry(entry_id)
        if not sessions:
            return
        await _async_cancel_deferred(runtime)
        for conversation_id, record in sessions:
            try:
                await runtime.client.async_close_task(record.task_ref)
            except MCPError as err:
                raise HomeAssistantError("OpenBot could not close the task") from err
            runtime.store.async_remove(conversation_id)

    hass.services.async_register(
        DOMAIN,
        SERVICE_CLOSE_TASK,
        _async_handle_close_task,
        schema=SERVICE_SCHEMA,
    )
