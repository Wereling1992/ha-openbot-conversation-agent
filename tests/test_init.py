"""Tests for setup/unload and the close_task service."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.openbot_conversation.client import MCPToolError
from custom_components.openbot_conversation.const import (
    ATTR_ENTRY_ID,
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
    SERVICE_CLOSE_TASK,
)

ENTRY_DATA = {
    CONF_MCP_URL: "https://openbot.example.test/mcp",
    CONF_API_KEY: "test-secret-key",
    CONF_AGENT_ID: "agent-1",
    CONF_GRACE_PERIOD: 10,
    CONF_HOLDING_PHRASE: DEFAULT_HOLDING_PHRASE,
}


def make_client():
    client = MagicMock()
    client.async_close_task = AsyncMock(return_value={"taskRef": "task-1", "accepted": True})
    client.async_close = AsyncMock()
    return client


async def setup_entry(hass, client, *, entry_id="entry-1"):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Kitchen", entry_id=entry_id, data=dict(ENTRY_DATA)
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    with patch(
        "custom_components.openbot_conversation.OpenBotMCPClient",
        return_value=client,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def test_setup_registers_service_and_unload_cleans_up(hass) -> None:
    """Setup registers the close_task service; unload removes it and flushes."""
    client = make_client()
    entry = await setup_entry(hass, client)
    assert hass.services.has_service(DOMAIN, SERVICE_CLOSE_TASK)
    assert entry.entry_id in hass.data[DOMAIN]

    with patch(
        "custom_components.openbot_conversation.OpenBotMCPClient",
        return_value=client,
    ):
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert not hass.services.has_service(DOMAIN, SERVICE_CLOSE_TASK)
    assert DOMAIN not in hass.data
    client.async_close.assert_awaited_once()


async def test_close_task_closes_and_forgets_entry_sessions(hass) -> None:
    """close_task calls close_task(taskRef) for each session of that entry."""
    client = make_client()
    entry = await setup_entry(hass, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-1", entry_id=entry.entry_id)
    runtime.store.async_set("conv-2", "task-2", "rcpt-2", entry_id=entry.entry_id)
    runtime.store.async_set("conv-3", "task-3", "rcpt-3", entry_id="other-entry")

    await hass.services.async_call(
        DOMAIN,
        SERVICE_CLOSE_TASK,
        {ATTR_ENTRY_ID: entry.entry_id},
        blocking=True,
    )

    closed = [call.args[0] for call in client.async_close_task.await_args_list]
    assert closed == ["task-1", "task-2"]
    assert runtime.store.sessions_for_entry(entry.entry_id) == []
    # Sessions of other entries are untouched.
    assert runtime.store.get("conv-3") is not None

    await hass.services.async_call(
        DOMAIN,
        SERVICE_CLOSE_TASK,
        {ATTR_ENTRY_ID: entry.entry_id},
        blocking=True,
    )
    assert client.async_close_task.await_count == 2


async def test_close_task_unknown_entry_raises(hass) -> None:
    """An unknown entry_id raises HomeAssistantError."""
    client = make_client()
    await setup_entry(hass, client)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CLOSE_TASK,
            {ATTR_ENTRY_ID: "missing"},
            blocking=True,
        )


async def test_close_task_client_failure_raises(hass) -> None:
    """An MCP failure while closing surfaces as HomeAssistantError."""
    client = make_client()
    client.async_close_task = AsyncMock(side_effect=MCPToolError("not_found"))
    entry = await setup_entry(hass, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-1", entry_id=entry.entry_id)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_CLOSE_TASK,
            {ATTR_ENTRY_ID: entry.entry_id},
            blocking=True,
        )
