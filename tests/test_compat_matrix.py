"""Compatibility matrix tests for Assist satellites (PLAN section 24, E8).

The matrix mirrors the README Compatibility table. Each row exercises the real
routing code with the way that client sends a request: an explicit
``satellite_id`` (Voice Preview Edition / Voice Satellite), a ``device_id``
whose device owns an ``assist_satellite`` entity (ESPHome voice assistant),
or no satellite at all (HA Companion App / web Assist).
"""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import make_client, patched_client  # noqa: F401
from test_deferred import COMPLETED, RUNNING, entity_for, say, setup_entry, wait_for

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation.const import CONF_FALLBACK_SATELLITE


async def test_voice_preview_edition_fast_answer_spoken_directly(
    hass, patched_client, announce_calls
) -> None:
    """Voice Preview Edition with a fast answer: spoken in the Assist reply, no announce."""
    client = make_client()
    await setup_entry(hass, patched_client, client, grace=3)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.voice_preview_kitchen")

    assert speech == "答案"
    assert announce_calls == []
    assert hass.data["openbot_conversation"]["entry-1"].defer_task is None


async def test_voice_preview_edition_slow_answer_announces_on_satellite(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """Voice Preview Edition with a slow answer: holding phrase, then announce on it."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(hass, patched_client, client, grace=1)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.voice_preview_kitchen")

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls == [
        {"entity_id": "assist_satellite.voice_preview_kitchen", "message": "答案"}
    ]


async def test_esphome_voice_assistant_resolved_from_device_id(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """ESPHome voice assistant: no satellite_id, resolved via the device's satellite entity."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    entry = await setup_entry(
        hass, patched_client, make_client(wait=RUNNING, result=COMPLETED), grace=1
    )
    sat_entry = MockConfigEntry(domain="esphome", entry_id="esphome-entry")
    sat_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=sat_entry.entry_id, identifiers={("esphome", "voice-assistant-1")}
    )
    er.async_get(hass).async_get_or_create(
        "assist_satellite",
        "esphome",
        "voice-assistant-1",
        device_id=device.id,
        suggested_object_id="living_room_voice_assistant",
    )
    assert entry.entry_id == "entry-1"
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, device_id=device.id)

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls[0]["entity_id"] == "assist_satellite.living_room_voice_assistant"
    assert announce_calls[0]["message"] == "答案"


async def test_companion_app_and_web_assist_poll_inline(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """Companion App / web Assist send no satellite: inline polling returns the answer."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "答案"
    assert announce_calls == []
    assert hass.data["openbot_conversation"]["entry-1"].defer_task is None


async def test_process_service_with_fallback_satellite_announces(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """Automation / conversation.process has no satellite: the fallback satellite announces."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(
        hass,
        patched_client,
        client,
        grace=1,
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.hall"},
    )
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.hall", "message": "答案"}]
