"""Tests for the OpenBot Conversation options flow (Phase 3.4)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
import voluptuous_serialize
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_validation as cv
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_conversation import ENTRY_DATA, make_client

from custom_components.openbot_conversation.client import MCPConnectionError
from custom_components.openbot_conversation.const import (
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_FALLBACK_SATELLITE,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
)

FETCH_PATH = "custom_components.openbot_conversation.options_flow.async_fetch_agents"
AGENTS = {"agent-1": "Kitchen (agent-1)", "agent-2": "Office (agent-2)"}
ENTITY_ID = "conversation.openbot_conversation_kitchen"


def install_patch(client):
    """Patch the client class used by async_setup_entry."""
    return patch("custom_components.openbot_conversation.OpenBotMCPClient", return_value=client)


async def setup_entry(hass, client, *, options=None, entry_id="entry-1"):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kitchen",
        entry_id=entry_id,
        data=dict(ENTRY_DATA),
        options=dict(options or {}),
        version=1,
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    with install_patch(client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def open_options(hass, entry, agents=AGENTS):
    fetch = AsyncMock(return_value=agents)
    with patch(FETCH_PATH, fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    return result, fetch


def _schema_key(schema, name):
    return next(key for key in schema.schema if getattr(key, "schema", key) == name)


def _schema_children(node):
    """Yield every sub-node of a voluptuous schema tree."""
    if isinstance(node, vol.Schema):
        for key, value in node.schema.items():
            yield key
            yield value
    elif isinstance(node, (vol.Any, vol.All)):
        yield from node.validators
    elif isinstance(node, vol.Marker):
        yield node.schema


async def test_options_form_defaults_and_agent_dropdown(hass) -> None:
    """Form prefills current values and offers the agent list when available."""
    client = make_client()
    entry = await setup_entry(hass, client, options={CONF_GRACE_PERIOD: 12})
    result, fetch = await open_options(hass, entry)

    fetch.assert_awaited_once_with(hass, ENTRY_DATA[CONF_MCP_URL], ENTRY_DATA[CONF_API_KEY])
    schema = result["data_schema"]
    assert schema({CONF_AGENT_ID: "agent-2"})[CONF_AGENT_ID] == "agent-2"
    with pytest.raises(vol.Invalid):
        schema({CONF_AGENT_ID: "agent-unknown"})

    assert _schema_key(schema, CONF_GRACE_PERIOD).default() == 12
    assert _schema_key(schema, CONF_HOLDING_PHRASE).default() == ENTRY_DATA[CONF_HOLDING_PHRASE]
    assert (
        _schema_key(schema, CONF_AGENT_ID).description["suggested_value"]
        == ENTRY_DATA[CONF_AGENT_ID]
    )
    assert _schema_key(schema, CONF_FALLBACK_SATELLITE).description["suggested_value"] is None


async def test_options_change_triggers_reload_and_applies(hass) -> None:
    """Saving options reloads the entry; the entity then uses the new values."""
    client = make_client()
    entry = await setup_entry(hass, client)
    result, _ = await open_options(hass, entry)

    reloaded_client = make_client()
    with (
        patch(FETCH_PATH, AsyncMock(return_value=AGENTS)),
        install_patch(reloaded_client),
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: "agent-2",
                CONF_GRACE_PERIOD: 20,
                CONF_HOLDING_PHRASE: "等等，搵緊",
                CONF_FALLBACK_SATELLITE: "assist_satellite.hall",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_AGENT_ID: "agent-2",
        CONF_GRACE_PERIOD: 20,
        CONF_HOLDING_PHRASE: "等等，搵緊",
        CONF_FALLBACK_SATELLITE: "assist_satellite.hall",
    }
    entity = hass.data["conversation"].get_entity(ENTITY_ID)
    assert entity is not None
    assert entity._grace_period() == 20
    assert entity._holding_phrase() == "等等，搵緊"
    assert entity._option(CONF_AGENT_ID) == "agent-2"
    assert entity._option(CONF_FALLBACK_SATELLITE) == "assist_satellite.hall"
    assert entity._runtime.client is reloaded_client


async def test_agent_change_clears_only_this_entry_sessions(hass) -> None:
    """Changing the agent forgets this entry's taskRefs; other entries keep theirs."""
    client = make_client()
    entry = await setup_entry(hass, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-1", entry_id=entry.entry_id)
    runtime.store.async_set("conv-2", "task-2", "rcpt-2", entry_id="other-entry")

    result, _ = await open_options(hass, entry)
    with (
        patch(FETCH_PATH, AsyncMock(return_value=AGENTS)),
        install_patch(make_client()),
    ):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: "agent-2",
                CONF_GRACE_PERIOD: 10,
                CONF_HOLDING_PHRASE: ENTRY_DATA[CONF_HOLDING_PHRASE],
            },
        )
        await hass.async_block_till_done()

    new_runtime = hass.data[DOMAIN][entry.entry_id]
    assert new_runtime.store.get("conv-1") is None
    assert new_runtime.store.get("conv-2") is not None


async def test_same_agent_keeps_sessions(hass) -> None:
    """Saving other options without changing agent keeps the stored sessions."""
    client = make_client()
    entry = await setup_entry(hass, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-1", entry_id=entry.entry_id)

    result, _ = await open_options(hass, entry)
    with (
        patch(FETCH_PATH, AsyncMock(return_value=AGENTS)),
        install_patch(make_client()),
    ):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: ENTRY_DATA[CONF_AGENT_ID],
                CONF_GRACE_PERIOD: 15,
                CONF_HOLDING_PHRASE: "",
            },
        )
        await hass.async_block_till_done()

    new_runtime = hass.data[DOMAIN][entry.entry_id]
    assert new_runtime.store.get("conv-1") is not None
    assert entry.options[CONF_GRACE_PERIOD] == 15
    # Empty holding phrase normalises back to the built-in default.
    assert entry.options[CONF_HOLDING_PHRASE] == DEFAULT_HOLDING_PHRASE


async def test_list_agents_failure_falls_back_to_text_agent_field(hass) -> None:
    """If list_agents fails, options still open with a free-text agent field."""
    client = make_client()
    entry = await setup_entry(hass, client)
    fetch = AsyncMock(side_effect=MCPConnectionError("down"))
    with patch(FETCH_PATH, fetch):
        result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    schema = result["data_schema"]
    assert schema({CONF_AGENT_ID: "  agent-manual  "})[CONF_AGENT_ID] == "  agent-manual  "

    with (
        patch(FETCH_PATH, fetch),
        install_patch(make_client()),
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: "  agent-manual  ",
                CONF_GRACE_PERIOD: 10,
                CONF_HOLDING_PHRASE: DEFAULT_HOLDING_PHRASE,
            },
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_AGENT_ID] == "agent-manual"


async def test_options_grace_out_of_range_rejected(hass) -> None:
    """Grace period range 3-60 is enforced in options too."""
    entry = await setup_entry(hass, make_client())
    result, _ = await open_options(hass, entry)
    with (
        patch(FETCH_PATH, AsyncMock(return_value=AGENTS)),
        pytest.raises(vol.Invalid),
    ):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: "agent-1",
                CONF_GRACE_PERIOD: 2,
                CONF_HOLDING_PHRASE: "",
            },
        )


async def test_clearing_fallback_satellite_removes_option(hass) -> None:
    """Omitting the fallback satellite clears the previously saved value."""
    entry = await setup_entry(
        hass, make_client(), options={CONF_FALLBACK_SATELLITE: "assist_satellite.hall"}
    )
    result, _ = await open_options(hass, entry)
    assert (
        _schema_key(result["data_schema"], CONF_FALLBACK_SATELLITE).description["suggested_value"]
        == "assist_satellite.hall"
    )
    with (
        patch(FETCH_PATH, AsyncMock(return_value=AGENTS)),
        install_patch(make_client()),
    ):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                CONF_AGENT_ID: ENTRY_DATA[CONF_AGENT_ID],
                CONF_GRACE_PERIOD: 10,
                CONF_HOLDING_PHRASE: DEFAULT_HOLDING_PHRASE,
            },
        )
        await hass.async_block_till_done()
    assert CONF_FALLBACK_SATELLITE not in entry.options


async def test_options_schema_has_no_none_literal_validator(hass) -> None:
    """The options schema tree must not contain a None literal validator.

    HA's newer probatio serializer raises "unable to serialize schema: None"
    on a None literal (the old ``vol.Any(None, ...)`` fallback validator).
    """
    entry = await setup_entry(
        hass, make_client(), options={CONF_FALLBACK_SATELLITE: "assist_satellite.hall"}
    )
    result, _ = await open_options(hass, entry)
    schema = result["data_schema"]

    nodes = list(_schema_children(schema))
    assert len(nodes) > 0
    assert all(node is not None for node in nodes)
    # The fallback field validates an entity id or is omitted (cleared).
    assert CONF_FALLBACK_SATELLITE not in schema({CONF_AGENT_ID: "agent-1"})
    with pytest.raises(vol.Invalid):
        schema({CONF_AGENT_ID: "agent-1", CONF_FALLBACK_SATELLITE: ""})
    with pytest.raises(vol.Invalid):
        schema({CONF_AGENT_ID: "agent-1", CONF_FALLBACK_SATELLITE: "light.hall"})
    assert (
        schema({CONF_AGENT_ID: "agent-1", CONF_FALLBACK_SATELLITE: "assist_satellite.hall"})[
            CONF_FALLBACK_SATELLITE
        ]
        == "assist_satellite.hall"
    )
    # The schema serialises for the UI (with and without a saved fallback).
    assert voluptuous_serialize.convert(schema, custom_serializer=cv.custom_serializer)

