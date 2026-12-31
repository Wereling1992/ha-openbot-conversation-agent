"""Tests for the agent busy hint (PLAN section 24, E10)."""

from __future__ import annotations

from unittest.mock import AsyncMock

from test_conversation import make_client, patched_client  # noqa: F401
from test_deferred import entity_for, say, setup_entry

from custom_components.openbot_conversation.client import MCPConnectionError
from custom_components.openbot_conversation.const import SPEECH_AGENT_BUSY


async def test_busy_agent_speaks_busy_hint(hass, patched_client) -> None:
    """busy=true in list_agents speaks the busy line and starts no task."""
    client = make_client()
    client.async_list_agents = AsyncMock(
        return_value=[{"id": "agent-1", "name": "Kitchen", "busy": True}]
    )
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == SPEECH_AGENT_BUSY
    assert "忙緊" in speech
    client.async_list_agents.assert_awaited_once()
    client.async_start_task.assert_not_awaited()
    client.async_wait_for_task.assert_not_awaited()


async def test_busy_agent_hint_is_localised(hass, patched_client) -> None:
    """The busy hint follows the request language (E4)."""
    client = make_client()
    client.async_list_agents = AsyncMock(return_value=[{"id": "agent-1", "busy": True}])
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, language="en")

    assert speech == "OpenBot is busy right now, please try again later"


async def test_idle_agent_starts_task(hass, patched_client) -> None:
    """busy=false keeps the normal start_task path."""
    client = make_client()
    client.async_list_agents = AsyncMock(return_value=[{"id": "agent-1", "busy": False}])
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "答案"
    client.async_list_agents.assert_awaited_once()
    client.async_start_task.assert_awaited_once()


async def test_busy_probe_failure_never_blocks(hass, patched_client) -> None:
    """A failing list_agents probe falls through to starting the task."""
    client = make_client()
    client.async_list_agents = AsyncMock(side_effect=MCPConnectionError("down"))
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "答案"
    client.async_start_task.assert_awaited_once()


async def test_follow_up_send_skips_busy_probe(hass, patched_client) -> None:
    """Continuing an existing task does not call list_agents again."""
    client = make_client()
    client.async_list_agents = AsyncMock(return_value=[{"id": "agent-1", "busy": False}])
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)
    await say(entity, hass, conversation_id="conv-1")
    client.async_list_agents.reset_mock()

    speech, _ = await say(entity, hass, conversation_id="conv-1")

    assert speech == "答案"
    client.async_list_agents.assert_not_awaited()
    client.async_send_task_message.assert_awaited_once()


async def test_send_not_found_busy_agent_speaks_busy(hass, patched_client) -> None:
    """When send falls back to start_task and the agent is busy, speak the hint."""
    from custom_components.openbot_conversation.client import MCPToolError

    client = make_client(send=MCPToolError("not_found"))
    client.async_list_agents = AsyncMock(return_value=[{"id": "agent-1", "busy": True}])
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data["openbot_conversation"][entry.entry_id]
    runtime.store.async_set("conv-1", "task-old", "rcpt-old", entry_id=entry.entry_id)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, conversation_id="conv-1")

    assert speech == SPEECH_AGENT_BUSY
    client.async_start_task.assert_not_awaited()
