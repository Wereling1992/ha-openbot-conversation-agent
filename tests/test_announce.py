"""Tests for satellite resolution, announce and background polling (Phase 3)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol
from homeassistant.exceptions import ServiceNotFound
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation.announce import (
    DeferredPoll,
    async_announce,
    resolve_satellite_id,
)
from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPToolError,
)
from custom_components.openbot_conversation.const import (
    POLL_BUDGET_SECONDS,
    POLL_INTERVAL,
    SPEECH_AUTH_ERROR,
    SPEECH_EMPTY_REPLY,
    SPEECH_NOT_FOUND,
    SPEECH_TASK_FAILED,
    SPEECH_TIMEOUT_ANNOUNCE,
    SPEECH_WAITING_FOR_PERSON,
)


@pytest.fixture
def announce_calls(hass):
    """Register a fake assist_satellite.announce service and record its calls."""
    calls: list[dict] = []

    async def handler(call):
        calls.append(dict(call.data))

    hass.services.async_register(
        "assist_satellite",
        "announce",
        handler,
        schema=vol.Schema({vol.Required("entity_id"): str, vol.Required("message"): str}),
    )
    return calls


def _fake_time():
    state = {"now": 0.0, "sleeps": []}

    async def fake_sleep(delay: float) -> None:
        state["sleeps"].append(delay)
        state["now"] += delay

    def clock() -> float:
        return state["now"]

    return state, fake_sleep, clock


def _client_with_results(*results):
    client = MagicMock()
    calls = {"n": 0}

    async def get_result(receipt):
        index = min(calls["n"], len(results) - 1)
        calls["n"] += 1
        value = results[index]
        if isinstance(value, BaseException):
            raise value
        return value

    client.async_get_task_result = AsyncMock(side_effect=get_result)
    client.calls = calls
    return client


RUNNING = {"state": "running", "answer": None}
COMPLETED = {"state": "completed", "answer": "答案", "files": []}


# --- satellite resolution -------------------------------------------------


async def test_resolve_prefers_satellite_id(hass) -> None:
    """Explicit satellite_id wins over device and fallback."""
    assert (
        resolve_satellite_id(hass, "assist_satellite.kitchen", "dev-1", "assist_satellite.fb")
        == "assist_satellite.kitchen"
    )


async def test_resolve_from_device_registry(hass) -> None:
    """No satellite_id: find the assist_satellite entity of the device."""
    entry = MockConfigEntry(domain="test", entry_id="entry-1")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "dev-1")}
    )
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "assist_satellite", "test", "sat-1", device_id=device.id, suggested_object_id="office"
    )
    ent_reg.async_get_or_create("light", "test", "light-1", device_id=device.id)

    assert (
        resolve_satellite_id(hass, None, device.id, "assist_satellite.fb")
        == "assist_satellite.office"
    )


async def test_resolve_falls_back_to_options_satellite(hass) -> None:
    """No satellite_id and no device satellite: use the configured fallback."""
    assert resolve_satellite_id(hass, None, None, "assist_satellite.fb") == "assist_satellite.fb"
    assert resolve_satellite_id(hass, None, None, None) is None


async def test_resolve_ignores_disabled_satellite_entity(hass) -> None:
    """A disabled registry entry is not used for announce."""
    entry = MockConfigEntry(domain="test", entry_id="entry-1")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "dev-2")}
    )
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "assist_satellite",
        "test",
        "sat-2",
        device_id=device.id,
        suggested_object_id="disabled",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert (
        resolve_satellite_id(hass, None, device.id, "assist_satellite.fb") == "assist_satellite.fb"
    )


# --- announce -------------------------------------------------------------


async def test_announce_calls_service(hass, announce_calls) -> None:
    """async_announce speaks on the given satellite."""
    assert await async_announce(hass, "assist_satellite.kitchen", "好") is True
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "好"}]


async def test_announce_without_satellite_is_skipped(hass, announce_calls) -> None:
    """No satellite: return False and do not call the service."""
    assert await async_announce(hass, None, "好") is False
    assert announce_calls == []


async def test_announce_service_error_is_swallowed(hass) -> None:
    """A missing/failing satellite service only logs and returns False."""
    hass.services.async_register(
        "assist_satellite",
        "announce",
        AsyncMock(side_effect=ServiceNotFound("assist_satellite", "announce")),
        schema=vol.Schema({vol.Required("entity_id"): str, vol.Required("message"): str}),
    )
    assert await async_announce(hass, "assist_satellite.kitchen", "好") is False


# --- DeferredPoll ---------------------------------------------------------


async def test_poll_uses_defaults_interval_and_budget(hass, announce_calls) -> None:
    """Defaults: poll every 5s, budget 1 hour."""
    assert (POLL_INTERVAL, POLL_BUDGET_SECONDS) == (5, 3600)
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(COMPLETED)
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert state["sleeps"] == [5.0]
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]


async def test_poll_until_completed(hass, announce_calls) -> None:
    """Keeps polling every 5s while running, announces once completed."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(RUNNING, RUNNING, COMPLETED)
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert state["sleeps"] == [5.0, 5.0, 5.0]
    assert client.calls["n"] == 3
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]


async def test_poll_stops_on_waiting_for_person(hass, announce_calls) -> None:
    """waiting_for_person is final: announce the waiting phrase and stop."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results({"state": "waiting_for_person", "answer": None}, COMPLETED)
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert announce_calls[0]["message"] == SPEECH_WAITING_FOR_PERSON


@pytest.mark.parametrize("state", ["failed", "interrupted", "cancelled"])
async def test_poll_stops_on_failed_states(hass, announce_calls, state) -> None:
    """Failed task states announce the failure and stop polling."""
    _, fake_sleep, clock = _fake_time()
    client = _client_with_results({"state": state, "answer": None})
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert announce_calls[0]["message"] == SPEECH_TASK_FAILED


async def test_poll_empty_answer(hass, announce_calls) -> None:
    """completed with empty answer announces the empty-reply phrase."""
    _, fake_sleep, clock = _fake_time()
    client = _client_with_results({"state": "completed", "answer": "  "})
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert announce_calls[0]["message"] == SPEECH_EMPTY_REPLY


async def test_poll_budget_expiry_announces_timeout(hass, announce_calls) -> None:
    """After the 1-hour budget, announce a timeout phrase and stop."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(RUNNING)

    def jump_clock() -> float:
        return state["now"]

    async def big_sleep(delay: float) -> None:
        state["sleeps"].append(delay)
        state["now"] += 1000.0

    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=big_sleep, clock=jump_clock
    )
    await job.async_run()
    # Deadline 3600: sleeps clamp interval to remaining time, then one more 5s poll.
    assert state["sleeps"][0] == 5.0
    assert max(state["sleeps"]) <= 5.0
    assert state["now"] >= 3600.0
    assert len(state["sleeps"]) == 4  # 1000, 2000, 3000, 4000 -> then budget spent
    assert announce_calls[0]["message"] == SPEECH_TIMEOUT_ANNOUNCE


async def test_poll_auth_error_stops_immediately(hass, announce_calls) -> None:
    """A revoked key during polling stops the job and announces the auth error."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(MCPAuthError("401"), COMPLETED)
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert state["sleeps"] == [5.0]
    assert announce_calls[0]["message"] == SPEECH_AUTH_ERROR


async def test_poll_not_found_stops_immediately(hass, announce_calls) -> None:
    """not_found on get_task_result stops the job with the not-found phrase."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(MCPToolError("not_found"))
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert announce_calls[0]["message"] == SPEECH_NOT_FOUND


async def test_poll_transient_errors_continue(hass, announce_calls) -> None:
    """Transient tool/connection errors are retried until the answer arrives."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(
        MCPConnectionError("timeout"), MCPToolError("operation_failed"), COMPLETED
    )
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", sleep=fake_sleep, clock=clock
    )
    await job.async_run()
    assert client.calls["n"] == 3
    assert state["sleeps"] == [5.0, 5.0, 5.0]
    assert announce_calls[0]["message"] == "答案"


async def test_poll_uses_pending_wait_result(hass, announce_calls) -> None:
    """A finished in-flight wait_for_task is reused without calling get_task_result."""
    _, fake_sleep, clock = _fake_time()
    client = _client_with_results(COMPLETED)
    pending = asyncio.get_running_loop().create_future()
    pending.set_result({"state": "completed", "answer": "等到喇", "files": []})
    job = DeferredPoll(
        hass,
        client,
        "rcpt-1",
        "assist_satellite.kitchen",
        pending_wait=pending,
        sleep=fake_sleep,
        clock=clock,
    )
    await job.async_run()
    assert client.calls["n"] == 0
    assert announce_calls[0]["message"] == "等到喇"


async def test_poll_pending_wait_failure_falls_back_to_polling(hass, announce_calls) -> None:
    """If the in-flight wait fails, fall back to polling get_task_result."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(COMPLETED)
    pending = asyncio.get_running_loop().create_future()
    pending.set_exception(MCPConnectionError("timeout"))
    job = DeferredPoll(
        hass,
        client,
        "rcpt-1",
        "assist_satellite.kitchen",
        pending_wait=pending,
        sleep=fake_sleep,
        clock=clock,
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert state["sleeps"] == [5.0]
    assert announce_calls[0]["message"] == "答案"


async def test_poll_pending_wait_running_falls_back_to_polling(hass, announce_calls) -> None:
    """A pending wait that returns a running state continues with get_task_result."""
    state, fake_sleep, clock = _fake_time()
    client = _client_with_results(COMPLETED)
    pending = asyncio.get_running_loop().create_future()
    pending.set_result(RUNNING)
    job = DeferredPoll(
        hass,
        client,
        "rcpt-1",
        "assist_satellite.kitchen",
        pending_wait=pending,
        sleep=fake_sleep,
        clock=clock,
    )
    await job.async_run()
    assert client.calls["n"] == 1
    assert state["sleeps"] == [5.0]
    assert announce_calls[0]["message"] == "答案"


async def test_poll_cancellation_cancels_pending_wait(hass, announce_calls) -> None:
    """Cancelling the job cancels its in-flight wait task and announces nothing."""
    _, fake_sleep, clock = _fake_time()
    client = _client_with_results(COMPLETED)
    pending = asyncio.ensure_future(asyncio.sleep(60))
    job = DeferredPoll(
        hass,
        client,
        "rcpt-1",
        "assist_satellite.kitchen",
        pending_wait=pending,
        sleep=fake_sleep,
        clock=clock,
    )
    task = asyncio.ensure_future(job.async_run())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pending.cancelled() or pending.done()
    assert announce_calls == []
    assert client.calls["n"] == 0


def test_constants_exported() -> None:
    """Sanity check that the module reads the shared constants."""
    assert announce_mod.POLL_INTERVAL == 5
    assert announce_mod.POLL_BUDGET_SECONDS == 3600
