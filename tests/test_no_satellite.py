"""T1-T7: inline polling when no assist_satellite is available (PLAN section 23)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import make_client, patched_client  # noqa: F401
from test_deferred import COMPLETED, RUNNING, entity_for, say, setup_entry, wait_for

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPToolError,
)
from custom_components.openbot_conversation.const import (
    DOMAIN,
    SPEECH_ACCESS_DENIED,
    SPEECH_AUTH_ERROR,
    SPEECH_NO_SATELLITE_TIMEOUT,
    SPEECH_NOT_FOUND,
    SPEECH_WAITING_FOR_PERSON,
)


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    """Keep inline polling tests instant."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)


async def test_t1_no_satellite_returns_completed_answer_without_defer(
    hass, patched_client, announce_calls
) -> None:
    """T1: no satellite, get_task_result completed at once -> answer, no defer, no announce."""
    client = make_client(
        wait=RUNNING,
        result={"state": "completed", "answer": "輪詢答案", "files": []},
    )
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)
    await asyncio.sleep(0.05)

    assert speech == "輪詢答案"
    assert hass.data[DOMAIN]["entry-1"].defer_task is None
    client.async_get_task_result.assert_awaited_once_with("rcpt-1")
    assert announce_calls == []


async def test_t2_no_satellite_polls_until_completed(
    hass, patched_client, announce_calls
) -> None:
    """T2: running -> running -> completed; polling stops after the answer."""
    client = make_client(wait=RUNNING)
    client.async_get_task_result = AsyncMock(
        side_effect=[
            RUNNING,
            RUNNING,
            {"state": "completed", "answer": "遲來答案", "files": []},
        ]
    )
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)
    await asyncio.sleep(0.05)

    assert speech == "遲來答案"
    assert client.async_get_task_result.await_count == 3
    assert hass.data[DOMAIN]["entry-1"].defer_task is None
    assert announce_calls == []


async def test_t3_no_satellite_budget_exhausted_returns_timeout(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """T3: every poll says running; the shortened budget ends with the timeout speech."""
    monkeypatch.setattr(conversation_mod, "NO_SATELLITE_BUDGET_SECONDS", 0.05)
    client = make_client(wait=RUNNING, result=RUNNING)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    loop = asyncio.get_running_loop()
    started = loop.time()
    speech, _ = await say(entity, hass)
    elapsed = loop.time() - started

    assert speech == SPEECH_NO_SATELLITE_TIMEOUT
    assert elapsed < 1.0
    assert 1 <= client.async_get_task_result.await_count <= 10
    assert hass.data[DOMAIN]["entry-1"].defer_task is None
    assert announce_calls == []


async def test_t4_no_satellite_auth_error_stops_immediately(
    hass, patched_client, announce_calls
) -> None:
    """T4: MCPAuthError while polling stops at once with the auth speech."""
    client = make_client(wait=RUNNING, result=MCPAuthError("401"))
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == SPEECH_AUTH_ERROR
    assert client.async_get_task_result.await_count == 1
    assert announce_calls == []


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("not_found", SPEECH_NOT_FOUND),
        ("access_denied", SPEECH_ACCESS_DENIED),
    ],
)
async def test_t5_no_satellite_terminal_tool_error_stops_immediately(
    hass, patched_client, announce_calls, code, expected
) -> None:
    """T5: not_found / access_denied while polling stops at once with its speech."""
    client = make_client(wait=RUNNING, result=MCPToolError(code))
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == expected
    assert client.async_get_task_result.await_count == 1
    assert announce_calls == []


async def test_t6_no_satellite_waiting_for_person_returns_speech(
    hass, patched_client, announce_calls
) -> None:
    """T6: waiting_for_person during inline polling returns the waiting speech."""
    client = make_client(wait=RUNNING, result={"state": "waiting_for_person", "answer": None})
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == SPEECH_WAITING_FOR_PERSON
    assert client.async_get_task_result.await_count == 1
    assert announce_calls == []


async def test_t7_with_satellite_still_defers_and_announces(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """T7 control group: with a satellite the old holding + defer + announce path runs."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result=COMPLETED)
    await setup_entry(hass, patched_client, client, grace=1)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, satellite_id="assist_satellite.kitchen")
    runtime = hass.data[DOMAIN]["entry-1"]

    assert speech == "等一等"
    assert runtime.defer_task is not None
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]
    client.async_get_task_result.assert_awaited_once_with("rcpt-1")


async def test_inline_poll_keeps_going_through_transient_errors(
    hass, patched_client, announce_calls
) -> None:
    """Transient tool/connection errors do not end the inline poll; the answer still lands."""
    client = make_client(wait=RUNNING)
    client.async_get_task_result = AsyncMock(
        side_effect=[
            MCPToolError("operation_failed"),
            MCPConnectionError("blip"),
            COMPLETED,
        ]
    )
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass)

    assert speech == "答案"
    assert client.async_get_task_result.await_count == 3
    assert announce_calls == []
