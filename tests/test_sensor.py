"""Tests for the companion status sensor (PLAN section 24, E2)."""

from __future__ import annotations

import asyncio
import json
import pathlib
from unittest.mock import AsyncMock

import yaml
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import ENTRY_DATA, make_client, patched_client  # noqa: F401
from test_deferred import COMPLETED, RUNNING, entity_for, say, setup_entry, wait_for

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation import sensor as sensor_mod
from custom_components.openbot_conversation.client import MCPAuthError
from custom_components.openbot_conversation.const import (
    CONF_AGENT_ID,
    DOMAIN,
)

SENSOR_ID = "sensor.openbot_conversation_kitchen_status"
FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _sensor_state(hass, entity_id: str = SENSOR_ID):
    state = hass.states.get(entity_id)
    assert state is not None, f"missing sensor state {entity_id}"
    return state


async def test_sensor_starts_idle(hass, patched_client) -> None:
    """A fresh entry exposes the sensor with state idle and no last reply."""
    client = make_client()
    await setup_entry(hass, patched_client, client)

    state = _sensor_state(hass)
    assert state.state == "idle"
    assert state.attributes["last_reply"] is None


async def test_sensor_completed_goes_done_then_idle(hass, patched_client, monkeypatch) -> None:
    """Fast completion: waiting -> done (with last_reply) -> idle after the reset delay."""
    monkeypatch.setattr(sensor_mod, "SENSOR_DONE_RESET_SECONDS", 0.05)
    client = make_client()
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "答案"
    state = _sensor_state(hass)
    assert state.state == "done"
    assert state.attributes["last_reply"] == "答案"

    await wait_for(lambda: _sensor_state(hass).state == "idle")
    assert _sensor_state(hass).attributes["last_reply"] == "答案"


async def test_sensor_shows_waiting_during_deferred_job(hass, patched_client, monkeypatch) -> None:
    """A deferred answer keeps the sensor waiting until the background poll finishes."""
    monkeypatch.setattr(sensor_mod, "SENSOR_DONE_RESET_SECONDS", 0.05)
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    gate = asyncio.Event()

    async def gated_wait(receipt, seconds):
        await gate.wait()
        return COMPLETED

    client = make_client()
    client.async_wait_for_task = AsyncMock(side_effect=gated_wait)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == "等一等"
    assert _sensor_state(hass).state == "waiting"
    gate.set()
    await wait_for(lambda: _sensor_state(hass).state == "done")
    assert _sensor_state(hass).attributes["last_reply"] == "答案"
    await wait_for(lambda: _sensor_state(hass).state == "idle")


async def test_sensor_auth_error_returns_to_idle(hass, patched_client, monkeypatch) -> None:
    """Auth errors never show as done: the sensor stays idle and keeps the old reply."""
    monkeypatch.setattr(sensor_mod, "SENSOR_DONE_RESET_SECONDS", 0.05)
    client = make_client()
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)
    await say(entity, hass)
    await wait_for(lambda: _sensor_state(hass).state == "idle")

    client.async_start_task = AsyncMock(side_effect=MCPAuthError("401"))
    speech, _ = await say(entity, hass, conversation_id="conv-2")

    assert speech != "答案"
    state = _sensor_state(hass)
    assert state.state == "idle"
    assert state.attributes["last_reply"] == "答案"


async def test_sensor_waiting_while_inline_polling(hass, patched_client, monkeypatch) -> None:
    """No satellite: the sensor is waiting during inline polling, then done."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    monkeypatch.setattr(sensor_mod, "SENSOR_DONE_RESET_SECONDS", 0.05)
    client = make_client(wait=RUNNING)
    client.async_get_task_result = AsyncMock(side_effect=[RUNNING, COMPLETED])
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    task = asyncio.create_task(say(entity, hass, language="en"))
    await wait_for(lambda: client.async_get_task_result.await_count >= 1)
    assert _sensor_state(hass).state == "waiting"
    speech, _ = await task

    assert speech == "答案"
    assert _sensor_state(hass).state == "done"
    await wait_for(lambda: _sensor_state(hass).state == "idle")


async def test_sensor_per_entry_independent(hass, patched_client) -> None:
    """Two entries each get their own status sensor."""
    client_a = make_client()
    client_b = make_client()
    install_a = patched_client(client_a)
    install_a.start()
    try:
        from homeassistant.setup import async_setup_component
        from pytest_homeassistant_custom_component.common import MockConfigEntry

        entry_a = MockConfigEntry(
            domain=DOMAIN, title="Kitchen", entry_id="entry-a", data=dict(ENTRY_DATA)
        )
        entry_a.add_to_hass(hass)
        assert await async_setup_component(hass, "homeassistant", {})
        assert await hass.config_entries.async_setup(entry_a.entry_id)
        install_b = patched_client(client_b)
        install_b.start()
        try:
            entry_b = MockConfigEntry(
                domain=DOMAIN,
                title="Office",
                entry_id="entry-b",
                data={**ENTRY_DATA, CONF_AGENT_ID: "agent-2"},
            )
            entry_b.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry_b.entry_id)
            await hass.async_block_till_done()
        finally:
            install_b.stop()
    finally:
        install_a.stop()

    assert hass.states.get(SENSOR_ID).state == "idle"
    assert hass.states.get("sensor.openbot_conversation_office_status").state == "idle"


async def test_lovelace_card_fixture_matches_sensor_snapshot(hass, patched_client) -> None:
    """The shipped Lovelace card fixture targets the real sensor and its last_reply."""
    client = make_client()
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)
    await say(entity, hass)

    card = yaml.safe_load((FIXTURES / "lovelace_status_card.yaml").read_text())
    expected = json.loads((FIXTURES / "lovelace_status_snapshot.json").read_text())

    assert card["type"] == "entities"
    assert [entry["entity"] for entry in card["entities"]] == [
        expected["entity_id"],
        expected["entity_id"],
    ]
    assert card["entities"][1]["attribute"] == "last_reply"

    state = _sensor_state(hass, expected["entity_id"])
    actual = {
        "entity_id": state.entity_id,
        "state": state.state,
        "attributes": {key: state.attributes.get(key) for key in expected["attributes"]},
    }
    assert actual == expected
