"""Tests for the broadcast service (PLAN section 25, E5)."""

from __future__ import annotations

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import make_client, patched_client  # noqa: F401
from test_deferred import setup_entry

from custom_components.openbot_conversation import BROADCAST_SCHEMA
from custom_components.openbot_conversation.const import (
    ATTR_ENTRY_ID,
    ATTR_MESSAGE,
    ATTR_SATELLITE_ID,
    CONF_FALLBACK_SATELLITE,
    DOMAIN,
    SERVICE_BROADCAST,
)


async def _broadcast(hass, **data) -> None:
    await hass.services.async_call(DOMAIN, SERVICE_BROADCAST, data, blocking=True)


async def test_bt1_entry_and_satellite_announces_once(hass, patched_client, announce_calls) -> None:
    """BT1: entry_id + satellite_id announces once on that satellite."""
    entry = await setup_entry(hass, patched_client, make_client())

    await _broadcast(
        hass,
        **{
            ATTR_ENTRY_ID: entry.entry_id,
            ATTR_SATELLITE_ID: "assist_satellite.kitchen",
            ATTR_MESSAGE: "Dinner is ready",
        },
    )

    assert announce_calls == [
        {"entity_id": "assist_satellite.kitchen", "message": "Dinner is ready"}
    ]


async def test_bt2_fallback_satellite_used_when_no_satellite(
    hass, patched_client, announce_calls
) -> None:
    """BT2: without satellite_id the entry's fallback satellite is used."""
    entry = await setup_entry(
        hass,
        patched_client,
        make_client(),
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.hall"},
    )

    await _broadcast(
        hass,
        **{ATTR_ENTRY_ID: entry.entry_id, ATTR_MESSAGE: "Hello there"},
    )

    assert announce_calls == [{"entity_id": "assist_satellite.hall", "message": "Hello there"}]


async def test_bt3_no_entry_tries_all_entries_and_first_satellite(
    hass, patched_client, announce_calls
) -> None:
    """BT3: no entry_id tries every loaded entry; a global first satellite is a last resort."""
    entry_a = await setup_entry(
        hass,
        patched_client,
        make_client(),
        entry_id="entry-a",
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.kitchen"},
    )
    entry_b = await setup_entry(
        hass, patched_client, make_client(), entry_id="entry-b", title="Office"
    )
    assert entry_a.entry_id == "entry-a" and entry_b.entry_id == "entry-b"
    er.async_get(hass).async_get_or_create(
        "assist_satellite", "test", "global-1", suggested_object_id="global_satellite"
    )

    await _broadcast(hass, **{ATTR_MESSAGE: "Everyone come here"})

    assert announce_calls == [
        {"entity_id": "assist_satellite.kitchen", "message": "Everyone come here"},
        {"entity_id": "assist_satellite.global_satellite", "message": "Everyone come here"},
    ]


async def test_bt4_no_satellite_raises(hass, patched_client, announce_calls) -> None:
    """BT4: with no satellite anywhere the service raises instead of failing silently."""
    entry = await setup_entry(hass, patched_client, make_client())

    with pytest.raises(HomeAssistantError, match="No assist_satellite available"):
        await _broadcast(
            hass,
            **{ATTR_ENTRY_ID: entry.entry_id, ATTR_MESSAGE: "Nobody hears this"},
        )
    assert announce_calls == []


async def test_bt5_blank_message_rejected_by_schema() -> None:
    """BT5: message is required and whitespace-only messages are rejected."""
    with pytest.raises(vol.Invalid):
        BROADCAST_SCHEMA({ATTR_ENTRY_ID: "entry-1"})
    with pytest.raises(vol.Invalid):
        BROADCAST_SCHEMA({ATTR_MESSAGE: "   "})
    assert BROADCAST_SCHEMA({ATTR_MESSAGE: "  hi  "}) == {ATTR_MESSAGE: "hi"}


async def test_bt6_unknown_entry_raises(hass, patched_client, announce_calls) -> None:
    """BT6: an unknown entry_id raises HomeAssistantError."""
    await setup_entry(hass, patched_client, make_client())

    with pytest.raises(HomeAssistantError, match="Unknown OpenBot Conversation config entry"):
        await _broadcast(
            hass,
            **{
                ATTR_ENTRY_ID: "missing",
                ATTR_SATELLITE_ID: "assist_satellite.kitchen",
                ATTR_MESSAGE: "Hello",
            },
        )
    assert announce_calls == []


async def test_bt7_entries_do_not_interfere(hass, patched_client, announce_calls) -> None:
    """BT7: each entry broadcasts only to its own fallback satellite."""
    await setup_entry(
        hass,
        patched_client,
        make_client(),
        entry_id="entry-a",
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.kitchen"},
    )
    await setup_entry(
        hass,
        patched_client,
        make_client(),
        entry_id="entry-b",
        title="Office",
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.office"},
    )

    await _broadcast(hass, **{ATTR_ENTRY_ID: "entry-a", ATTR_MESSAGE: "For the kitchen"})
    assert announce_calls == [
        {"entity_id": "assist_satellite.kitchen", "message": "For the kitchen"}
    ]

    await _broadcast(hass, **{ATTR_ENTRY_ID: "entry-b", ATTR_MESSAGE: "For the office"})
    assert announce_calls == [
        {"entity_id": "assist_satellite.kitchen", "message": "For the kitchen"},
        {"entity_id": "assist_satellite.office", "message": "For the office"},
    ]
