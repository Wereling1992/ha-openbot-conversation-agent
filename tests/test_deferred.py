"""Entity-level tests for grace period deferral and background announce (Phase 3)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.components.conversation import ConversationInput
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import ENTITY_ID, ENTRY_DATA, make_client, patched_client  # noqa: F401

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation.const import (
    ATTR_ENTRY_ID,
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_FALLBACK_SATELLITE,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DEFAULT_HOLDING_PHRASE,
    DEFAULT_LANGUAGE,
    DOMAIN,
    SERVICE_CLOSE_TASK,
    SPEECH_WAITING_FOR_PERSON,
)

COMPLETED = {"state": "completed", "answer": "答案", "files": []}
RUNNING = {"state": "running", "answer": None}


async def setup_entry(
    hass,
    install_patch,
    client,
    *,
    grace: float | None = None,
    options: dict | None = None,
    entry_id: str = "entry-1",
    title: str = "Kitchen",
):
    """Add a config entry with optional grace override/options and set it up."""
    data = dict(ENTRY_DATA)
    if grace is not None:
        data[CONF_GRACE_PERIOD] = grace
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        entry_id=entry_id,
        data=data,
        options=dict(options or {}),
        version=1,
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    with install_patch(client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


def entity_for(hass, entity_id: str = ENTITY_ID):
    return hass.data["conversation"].get_entity(entity_id)


async def say(
    entity,
    hass,
    text: str = "hi",
    *,
    conversation_id: str = "conv-1",
    satellite_id: str | None = None,
    device_id: str | None = None,
    language: str = "zh-HK",
):
    """Call the entity directly so satellite_id/device_id can be supplied."""
    user_input = ConversationInput(
        text=text,
        context=Context(),
        conversation_id=conversation_id,
        device_id=device_id,
        satellite_id=satellite_id,
        language=language,
        agent_id=entity.entity_id,
    )
    result = await entity._async_handle_message(user_input, None)
    return result.response.speech["plain"]["speech"], result


async def wait_for(predicate, timeout: float = 2.0) -> None:
    """Await a condition polled every 10ms."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


async def test_grace_timeout_returns_holding_and_announces_late_answer(
    hass, patched_client, announce_calls
) -> None:
    """Grace expires -> holding phrase now; the in-flight wait's answer is announced later."""
    state = {"wait_finished": False}

    async def slow_wait(receipt, seconds):
        await asyncio.sleep(0.25)
        state["wait_finished"] = True
        return {"state": "completed", "answer": "遲來的答案", "files": []}

    client = make_client()
    client.async_wait_for_task = AsyncMock(side_effect=slow_wait)
    await setup_entry(hass, patched_client, client, grace=0.05)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == "等一等"
    assert state["wait_finished"] is False
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "遲來的答案"}]
    # The pending wait_for_task result was reused, so no extra get_task_result call.
    client.async_get_task_result.assert_not_awaited()


async def test_answer_within_grace_does_not_defer(hass, patched_client, announce_calls) -> None:
    """Fast answer inside the grace period: returned immediately, no background job."""
    client = make_client()
    await setup_entry(hass, patched_client, client, grace=5)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == "答案"
    assert announce_calls == []
    runtime = hass.data[DOMAIN]["entry-1"]
    assert runtime.defer_task is None


async def test_wait_returning_running_defers_and_polls(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """wait_for_task says 'running' -> holding phrase, background polls get_task_result."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(hass, patched_client, client, grace=1)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]
    client.async_get_task_result.assert_awaited_once_with("rcpt-1")


async def test_waiting_for_person_after_grace_is_announced(
    hass, patched_client, announce_calls
) -> None:
    """waiting_for_person arriving after the grace period is announced, not held."""

    async def slow_wait(receipt, seconds):
        await asyncio.sleep(0.15)
        return {"state": "waiting_for_person", "answer": None}

    client = make_client()
    client.async_wait_for_task = AsyncMock(side_effect=slow_wait)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")
    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls[0]["message"] == SPEECH_WAITING_FOR_PERSON


async def test_no_satellite_skips_defer(hass, patched_client, announce_calls, monkeypatch) -> None:
    """No satellite: no background job; the entity polls inline and returns the answer (T1)."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)
    await asyncio.sleep(0.05)

    assert speech == "答案"
    assert hass.data[DOMAIN]["entry-1"].defer_task is None
    client.async_get_task_result.assert_awaited_once_with("rcpt-1")
    assert announce_calls == []


async def test_default_holding_phrase_with_satellite(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """An empty holding phrase still falls back to the default when a satellite defers."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(
        hass, patched_client, client, grace=1, options={CONF_HOLDING_PHRASE: ""}
    )
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == DEFAULT_HOLDING_PHRASE
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]


async def test_device_id_resolves_satellite_for_announce(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """No satellite_id: the device's assist_satellite entity receives the announce."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    entry = await setup_entry(
        hass, patched_client, make_client(wait=RUNNING, result=COMPLETED), grace=1
    )
    sat_entry = MockConfigEntry(domain="assist_satellite", entry_id="sat-entry")
    sat_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=sat_entry.entry_id, identifiers={("test", "voice-pe")}
    )
    er.async_get(hass).async_get_or_create(
        "assist_satellite",
        "test",
        "voice-pe",
        device_id=device.id,
        suggested_object_id="kitchen_voice",
    )
    assert entry.entry_id == "entry-1"
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, device_id=device.id)

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls[0]["entity_id"] == "assist_satellite.kitchen_voice"
    assert announce_calls[0]["message"] == "答案"


async def test_options_fallback_satellite_used_for_announce(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """No satellite_id/device: options fallback_satellite receives the announce."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    await setup_entry(
        hass,
        patched_client,
        make_client(wait=RUNNING, result=COMPLETED),
        grace=1,
        options={CONF_FALLBACK_SATELLITE: "assist_satellite.hall"},
    )
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "等一等"
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.hall", "message": "答案"}]


async def test_single_deferred_job_per_entry_newest_wins(
    hass, patched_client, announce_calls
) -> None:
    """D6: a second deferral on the same entry replaces the first job."""
    gates = [asyncio.Event(), asyncio.Event()]

    async def gated_wait(receipt, seconds):
        index = int(receipt.split("-")[-1]) - 1
        await gates[index].wait()
        return {"state": "completed", "answer": f"答案{index + 1}", "files": []}

    client = make_client()
    client.async_wait_for_task = AsyncMock(side_effect=gated_wait)
    client.async_start_task = AsyncMock(
        side_effect=[
            {"taskRef": "task-1", "receipt": "rcpt-1", "state": "running"},
            {"taskRef": "task-2", "receipt": "rcpt-2", "state": "running"},
        ]
    )
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)
    runtime = hass.data[DOMAIN]["entry-1"]

    first, _ = await say(
        entity, hass, conversation_id="conv-1", satellite_id="assist_satellite.kitchen"
    )
    task1 = runtime.defer_task
    assert task1 is not None and not task1.done()

    second, _ = await say(
        entity, hass, conversation_id="conv-2", satellite_id="assist_satellite.kitchen"
    )
    task2 = runtime.defer_task
    assert first == second == "等一等"

    await wait_for(lambda: task1 is not None and task1.done())
    assert task2 is not None and task2 is not task1
    gates[0].set()  # the superseded turn finishing must not announce
    gates[1].set()
    await wait_for(lambda: announce_calls)
    await asyncio.sleep(0.05)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案2"}]


async def test_options_override_grace_and_holding_phrase(
    hass, patched_client, announce_calls
) -> None:
    """Options grace period and holding phrase win over config entry data."""
    state = {"finished": False}

    async def slow_wait(receipt, seconds):
        await asyncio.sleep(0.2)
        state["finished"] = True
        return COMPLETED

    client = make_client()
    client.async_wait_for_task = AsyncMock(side_effect=slow_wait)
    await setup_entry(
        hass,
        patched_client,
        client,
        grace=10,
        options={CONF_GRACE_PERIOD: 0.02, CONF_HOLDING_PHRASE: "等等，搵緊"},
    )
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")

    assert speech == "等等，搵緊"
    assert state["finished"] is False
    await wait_for(lambda: announce_calls)
    assert announce_calls[0]["message"] == "答案"


async def test_unload_cancels_deferred_job(hass, patched_client, announce_calls) -> None:
    """Unloading the entry cancels the single background poll task."""
    client = make_client()

    async def long_wait(receipt, seconds):
        await asyncio.sleep(5)
        return COMPLETED

    client.async_wait_for_task = AsyncMock(side_effect=long_wait)
    entry = await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)
    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")
    assert speech == "等一等"
    task = hass.data[DOMAIN][entry.entry_id].defer_task
    assert task is not None and not task.done()

    with patched_client(client):
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    assert task.cancelled()
    assert entry.entry_id not in hass.data.get(DOMAIN, {})
    assert announce_calls == []


async def test_close_task_service_cancels_deferred_job(
    hass, patched_client, announce_calls
) -> None:
    """The close_task service stops the background poll before closing the task."""
    client = make_client(wait=RUNNING)
    entry = await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)
    await say(entity, hass, satellite_id="assist_satellite.kitchen")
    task = hass.data[DOMAIN][entry.entry_id].defer_task
    assert task is not None and not task.done()

    await hass.services.async_call(
        DOMAIN, SERVICE_CLOSE_TASK, {ATTR_ENTRY_ID: entry.entry_id}, blocking=True
    )

    await wait_for(lambda: task.done())
    assert task.cancelled()
    client.async_close_task.assert_awaited_once_with("task-1")
    assert hass.data[DOMAIN][entry.entry_id].defer_task is None


async def test_missing_language_uses_default_constant(hass, patched_client) -> None:
    """Empty language falls back to DEFAULT_LANGUAGE from const.py."""
    client = make_client()
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, result = await say(entity, hass, language="")

    assert speech == "答案"
    assert result.response.language == DEFAULT_LANGUAGE
    assert DEFAULT_HOLDING_PHRASE != DEFAULT_LANGUAGE
    assert isinstance(CONF_AGENT_ID, str) and CONF_API_KEY and CONF_MCP_URL
    assert isinstance(MagicMock, type)
