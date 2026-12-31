"""OpenBot Conversation integration setup."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .announce import async_announce, resolve_satellite_id
from .client import MCPError, OpenBotMCPClient
from .const import (
    ASSIST_SATELLITE_DOMAIN,
    ATTR_ENTRY_ID,
    ATTR_MESSAGE,
    ATTR_SATELLITE_ID,
    CONF_API_KEY,
    CONF_FALLBACK_SATELLITE,
    CONF_MCP_URL,
    DOMAIN,
    SERVICE_BROADCAST,
    SERVICE_CLOSE_TASK,
)
from .session import SessionStore
from .status import OpenBotStatus

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.CONVERSATION, Platform.SENSOR]
SERVICE_SCHEMA = vol.Schema({vol.Required(ATTR_ENTRY_ID): cv.string})
BROADCAST_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): cv.string,
        vol.Optional(ATTR_SATELLITE_ID): cv.string,
        vol.Required(ATTR_MESSAGE): vol.All(cv.string, vol.Strip, vol.Length(min=1)),
    }
)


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
            hass.services.async_remove(DOMAIN, SERVICE_BROADCAST)
            hass.data.pop(DOMAIN)
    return unload_ok


def _fallback_satellite(hass: HomeAssistant, entry_id: str) -> str | None:
    """Return the entry's configured fallback satellite, if any."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None:
        return None
    fallback = entry.options.get(CONF_FALLBACK_SATELLITE) or entry.data.get(
        CONF_FALLBACK_SATELLITE
    )
    return fallback or None


def _first_satellite(hass: HomeAssistant) -> str | None:
    """Return the first enabled assist_satellite entity, if any."""
    registry = er.async_get(hass)
    for entry in sorted(registry.entities.values(), key=lambda item: item.entity_id):
        if entry.domain == ASSIST_SATELLITE_DOMAIN and entry.disabled_by is None:
            return entry.entity_id
    return None


def _async_register_services(hass: HomeAssistant) -> None:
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

    async def _async_handle_broadcast(call: ServiceCall) -> None:
        requested_entry = (call.data.get(ATTR_ENTRY_ID) or "").strip() or None
        satellite_id = (call.data.get(ATTR_SATELLITE_ID) or "").strip() or None
        message = call.data[ATTR_MESSAGE]
        runtimes: dict[str, OpenBotRuntime] = hass.data.get(DOMAIN, {})
        if requested_entry is not None:
            if requested_entry not in runtimes:
                raise HomeAssistantError(
                    f"Unknown OpenBot Conversation config entry: {requested_entry}"
                )
            targets = [requested_entry]
        else:
            targets = list(runtimes)
        sent_to: set[str] = set()
        found_any = False
        for entry_id in targets:
            fallback = _fallback_satellite(hass, entry_id)
            target = resolve_satellite_id(hass, satellite_id, None, fallback)
            if target is None:
                target = _first_satellite(hass)
            if target is None or target in sent_to:
                continue
            found_any = True
            sent_to.add(target)
            if await async_announce(hass, target, message):
                _LOGGER.info("Broadcast sent to %s", target)
            else:
                _LOGGER.warning("Broadcast failed on %s", target)
        if not found_any:
            raise HomeAssistantError("No assist_satellite available to broadcast on")

    if not hass.services.has_service(DOMAIN, SERVICE_CLOSE_TASK):
        hass.services.async_register(
            DOMAIN,
            SERVICE_CLOSE_TASK,
            _async_handle_close_task,
            schema=SERVICE_SCHEMA,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_BROADCAST):
        hass.services.async_register(
            DOMAIN,
            SERVICE_BROADCAST,
            _async_handle_broadcast,
            schema=BROADCAST_SCHEMA,
        )
