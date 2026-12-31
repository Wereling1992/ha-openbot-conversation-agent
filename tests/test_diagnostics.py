"""Tests for config entry diagnostics (PLAN section 24, E9)."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import ENTRY_DATA, make_client, patched_client  # noqa: F401
from test_deferred import COMPLETED, entity_for, say, setup_entry, wait_for

from custom_components.openbot_conversation.const import (
    CONF_API_KEY,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DOMAIN,
    MCP_CLIENT_VERSION,
)
from custom_components.openbot_conversation.diagnostics import (
    async_get_config_entry_diagnostics,
)

SECRET = "test-secret-key"


async def test_diagnostics_redacts_key_and_reports_runtime(hass, patched_client) -> None:
    """Diagnostics show redacted config, runtime state and no raw API key."""
    client = make_client()
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-1", entry_id=entry.entry_id)
    entity = entity_for(hass)
    await say(entity, hass)

    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag, default=str)

    assert diag["version"] == MCP_CLIENT_VERSION
    assert diag["entry"]["data"][CONF_API_KEY] == "**REDACTED**"
    assert diag["entry"]["data"][CONF_MCP_URL] == ENTRY_DATA[CONF_MCP_URL]
    assert diag["runtime"]["session_count"] == 1
    assert diag["runtime"]["has_deferred_job"] is False
    assert diag["runtime"]["status"] in ("idle", "done")
    assert SECRET not in dumped
    assert "test-secret" not in dumped


async def test_diagnostics_redacts_url_credentials_and_options(hass, patched_client) -> None:
    """URL userinfo and any accidental key echo in options are masked too."""
    client = make_client()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kitchen",
        entry_id="entry-1",
        data={
            **ENTRY_DATA,
            CONF_MCP_URL: "https://user:pass@openbot.example.test/mcp",
        },
        options={CONF_HOLDING_PHRASE: f"my key is {SECRET}"},
        version=1,
    )
    entry.add_to_hass(hass)
    with patched_client(client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag, default=str)

    assert diag["entry"]["data"][CONF_MCP_URL] == "https://openbot.example.test/mcp"
    assert "user:pass" not in dumped
    assert "pass@" not in dumped
    assert SECRET not in dumped
    assert diag["entry"]["options"][CONF_HOLDING_PHRASE] == "my key is **REDACTED**"


async def test_diagnostics_reports_deferred_job(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """A running background poll is visible as has_deferred_job=true."""
    from test_deferred import RUNNING

    from custom_components.openbot_conversation import announce as announce_mod

    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    entry = await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)
    await say(entity, hass, satellite_id="assist_satellite.kitchen")

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["runtime"]["status"] == "waiting"
    assert diag["runtime"]["has_deferred_job"] is True

    task = hass.data[DOMAIN][entry.entry_id].defer_task
    await wait_for(lambda: task.done())
