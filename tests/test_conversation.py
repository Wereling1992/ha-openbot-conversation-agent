"""Tests for the conversation entity, error mapping and session lifecycle."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPEmptyReplyError,
    MCPRateLimitError,
    MCPToolError,
    MCPUnavailableError,
)
from custom_components.openbot_conversation.const import (
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
    SPEECH_ACCESS_DENIED,
    SPEECH_AUTH_ERROR,
    SPEECH_BUDGET,
    SPEECH_BUSY,
    SPEECH_CONNECTION_ERROR,
    SPEECH_EMPTY_REPLY,
    SPEECH_NOT_FOUND,
    SPEECH_OUTCOME_UNKNOWN,
    SPEECH_PROVIDER_UNAVAILABLE,
    SPEECH_RATE_LIMIT,
    SPEECH_TASK_FAILED,
    SPEECH_UNAVAILABLE,
    SPEECH_UNKNOWN_ERROR,
    SPEECH_WAITING_FOR_PERSON,
)

ENTITY_ID = "conversation.openbot_conversation_kitchen"
ENTRY_DATA = {
    CONF_MCP_URL: "https://openbot.example.test/mcp",
    CONF_API_KEY: "test-secret-key",
    CONF_AGENT_ID: "agent-1",
    CONF_GRACE_PERIOD: 10,
    CONF_HOLDING_PHRASE: "等一等",
}


def make_client(
    *,
    start=None,
    send=None,
    wait=None,
    result=None,
    close=None,
):
    """Build a MagicMock client with async methods."""

    def mock(value, default):
        if value is None:
            value = default
        if isinstance(value, BaseException):
            return AsyncMock(side_effect=value)
        return AsyncMock(return_value=value)

    client = MagicMock()
    client.async_start_task = mock(
        start, {"taskRef": "task-1", "receipt": "rcpt-1", "state": "running"}
    )
    client.async_send_task_message = mock(
        send, {"taskRef": "task-1", "receipt": "rcpt-2", "state": "running"}
    )
    client.async_wait_for_task = mock(
        wait,
        {"receipt": "rcpt-1", "state": "completed", "answer": "答案", "files": []},
    )
    client.async_get_task_result = mock(
        result,
        {"receipt": "rcpt-1", "state": "completed", "answer": "舊答案", "files": []},
    )
    client.async_close_task = mock(close, {"taskRef": "task-1", "accepted": True})
    client.async_close = AsyncMock()
    return client


@pytest.fixture
def patched_client():
    """Patch the client class used in async_setup_entry."""
    clients: list = []

    def _install(client):
        clients.append(client)
        return patch(
            "custom_components.openbot_conversation.OpenBotMCPClient",
            return_value=client,
        )

    return _install


async def setup_entry(hass, install_patch, client, *, entry_id="entry-1", title="Kitchen"):
    """Add a config entry and set it up with a mocked client."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        entry_id=entry_id,
        data=dict(ENTRY_DATA),
        version=1,
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    with install_patch(client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def process(
    hass,
    text="hello",
    *,
    conversation_id=None,
    entity_id=ENTITY_ID,
    language="zh-HK",
):
    """Call conversation.process and return (speech, payload)."""
    data = {"text": text, "agent_id": entity_id, "language": language}
    if conversation_id is not None:
        data["conversation_id"] = conversation_id
    result = await hass.services.async_call(
        "conversation", "process", data, blocking=True, return_response=True
    )
    return result["response"]["speech"]["plain"]["speech"], result


async def test_entity_attributes(hass, patched_client) -> None:
    """Entity is created with MATCH_ALL, no streaming, and no CONTROL."""
    client = make_client()
    await setup_entry(hass, patched_client, client)

    entity = hass.data["conversation"].get_entity(ENTITY_ID)
    assert entity is not None
    assert entity.supported_languages == "*"
    assert entity.supports_streaming is False
    assert int(entity.supported_features) == 0


async def test_first_message_starts_task_and_returns_answer(hass, patched_client) -> None:
    """New conversation -> start_task -> wait_for_task -> answer."""
    client = make_client()
    await setup_entry(hass, patched_client, client)

    speech, payload = await process(hass, "而家幾點", conversation_id="conv-1")

    assert speech == "答案"
    assert payload["conversation_id"] == "conv-1"
    assert payload["continue_conversation"] is False
    client.async_start_task.assert_awaited_once()
    agent_id, text, request_id = client.async_start_task.await_args.args
    assert (agent_id, text) == ("agent-1", "而家幾點")
    assert isinstance(request_id, str) and len(request_id) >= 16
    client.async_wait_for_task.assert_awaited_once_with("rcpt-1", 25)
    client.async_send_task_message.assert_not_awaited()


async def test_follow_up_uses_send_task_message_with_new_request_id(hass, patched_client) -> None:
    """Second message within TTL continues the same task with a new requestId."""
    client = make_client()
    await setup_entry(hass, patched_client, client)
    await process(hass, "first", conversation_id="conv-1")
    first_request_id = client.async_start_task.await_args.args[2]

    speech, _ = await process(hass, "second", conversation_id="conv-1")

    assert speech == "答案"
    client.async_send_task_message.assert_awaited_once()
    task_ref, text, request_id = client.async_send_task_message.await_args.args
    assert (task_ref, text) == ("task-1", "second")
    assert request_id != first_request_id
    assert client.async_wait_for_task.await_args.args == ("rcpt-2", 25)


async def test_new_conversation_id_starts_new_task(hass, patched_client) -> None:
    """A different conversation_id does not reuse the previous task."""
    client = make_client()
    await setup_entry(hass, patched_client, client)
    await process(hass, "one", conversation_id="conv-1")
    await process(hass, "two", conversation_id="conv-2")
    assert client.async_start_task.await_count == 2
    client.async_send_task_message.assert_not_awaited()


async def test_session_expires_after_5_minutes(hass, patched_client) -> None:
    """After 300s without activity the next message starts a new task."""
    client = make_client()
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    clock = {"now": 1000.0}
    runtime.store._now = lambda: clock["now"]

    await process(hass, "one", conversation_id="conv-1")
    clock["now"] = 1299.0
    await process(hass, "two", conversation_id="conv-1")
    assert client.async_send_task_message.await_count == 1

    clock["now"] = 1299.0 + 301.0
    await process(hass, "three", conversation_id="conv-1")
    assert client.async_start_task.await_count == 2


async def test_session_persists_across_reload(hass, patched_client) -> None:
    """After unload + setup the stored conversation still uses send_task_message."""
    client1 = make_client()
    entry = await setup_entry(hass, patched_client, client1)
    await process(hass, "one", conversation_id="conv-1")

    with patched_client(client1):
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()

    client2 = make_client()
    with patched_client(client2):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    speech, _ = await process(hass, "two", conversation_id="conv-1")
    assert speech == "答案"
    client2.async_send_task_message.assert_awaited_once()
    client2.async_start_task.assert_not_awaited()
    assert client2.async_send_task_message.await_args.args[0] == "task-1"


async def test_send_not_found_falls_back_to_new_task(hass, patched_client) -> None:
    """An expired/closed taskRef (not_found) starts a new task transparently."""
    client = make_client(
        send=MCPToolError("not_found"),
        start={"taskRef": "task-2", "receipt": "rcpt-9", "state": "running"},
    )
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-old", "rcpt-old", entry_id=entry.entry_id)

    speech, _ = await process(hass, "again", conversation_id="conv-1")

    assert speech == "答案"
    client.async_send_task_message.assert_awaited_once()
    client.async_start_task.assert_awaited_once()
    assert client.async_wait_for_task.await_args.args == ("rcpt-9", 25)
    record = runtime.store.get("conv-1")
    assert record is not None and record.task_ref == "task-2"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MCPAuthError("401"), SPEECH_AUTH_ERROR),
        (MCPRateLimitError("429"), SPEECH_RATE_LIMIT),
        (MCPUnavailableError("503"), SPEECH_UNAVAILABLE),
        (MCPEmptyReplyError("bad json"), SPEECH_EMPTY_REPLY),
        (MCPConnectionError("timeout"), SPEECH_CONNECTION_ERROR),
        (MCPToolError("provider_unavailable"), SPEECH_PROVIDER_UNAVAILABLE),
        (MCPToolError("rate_limited"), SPEECH_RATE_LIMIT),
        (MCPToolError("concurrency_limited"), SPEECH_BUSY),
        (MCPToolError("budget_limited"), SPEECH_BUDGET),
        (MCPToolError("outcome_unknown"), SPEECH_OUTCOME_UNKNOWN),
        (MCPToolError("access_denied"), SPEECH_ACCESS_DENIED),
        (MCPToolError("not_found"), SPEECH_NOT_FOUND),
        (MCPToolError("operation_failed"), SPEECH_UNKNOWN_ERROR),
        (MCPToolError("something_new"), SPEECH_UNKNOWN_ERROR),
    ],
)
async def test_error_mapping_on_start_task(hass, patched_client, error, expected) -> None:
    """Every documented failure maps to a spoken error, never an exception."""
    client = make_client(start=error)
    await setup_entry(hass, patched_client, client)

    speech, _ = await process(hass, "hi", conversation_id="conv-1")

    assert speech == expected
    client.async_wait_for_task.assert_not_awaited()


async def test_outcome_unknown_on_send_checks_previous_receipt_running(
    hass, patched_client
) -> None:
    """outcome_unknown on send: check get_task_result, then wait on old receipt."""
    client = make_client(
        send=MCPToolError("outcome_unknown"),
        result={"receipt": "rcpt-old", "state": "running", "answer": None, "files": []},
        wait={"receipt": "rcpt-old", "state": "completed", "answer": "最終答案", "files": []},
    )
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-old", entry_id=entry.entry_id)

    speech, _ = await process(hass, "follow up", conversation_id="conv-1")

    assert speech == "最終答案"
    client.async_get_task_result.assert_awaited_once_with("rcpt-old")
    client.async_wait_for_task.assert_awaited_once_with("rcpt-old", 25)


async def test_outcome_unknown_on_send_when_previous_completed(hass, patched_client) -> None:
    """outcome_unknown on send with a finished previous task reports it."""
    client = make_client(
        send=MCPToolError("outcome_unknown"),
        result={"receipt": "rcpt-old", "state": "completed", "answer": "舊", "files": []},
    )
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-old", entry_id=entry.entry_id)

    speech, _ = await process(hass, "follow up", conversation_id="conv-1")

    assert speech == SPEECH_OUTCOME_UNKNOWN
    client.async_wait_for_task.assert_not_awaited()


async def test_outcome_unknown_on_send_check_fails(hass, patched_client) -> None:
    """A failing get_task_result after outcome_unknown maps its error."""
    client = make_client(
        send=MCPToolError("outcome_unknown"),
        result=MCPConnectionError("down"),
    )
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]
    runtime.store.async_set("conv-1", "task-1", "rcpt-old", entry_id=entry.entry_id)

    speech, _ = await process(hass, "follow up", conversation_id="conv-1")
    assert speech == SPEECH_CONNECTION_ERROR


async def test_wait_for_task_error_is_spoken_and_session_kept(hass, patched_client) -> None:
    """A wait_for_task failure is spoken; the stored taskRef remains usable."""
    client = make_client(wait=MCPConnectionError("timeout"))
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]

    speech, _ = await process(hass, "hi", conversation_id="conv-1")

    assert speech == SPEECH_CONNECTION_ERROR
    record = runtime.store.get("conv-1")
    assert record is not None
    assert record.task_ref == "task-1"
    assert record.receipt == "rcpt-1"


@pytest.mark.parametrize(
    ("wait_result", "expected"),
    [
        ({"state": "completed", "answer": "好"}, "好"),
        ({"state": "completed", "answer": ""}, SPEECH_EMPTY_REPLY),
        ({"state": "completed", "answer": None}, SPEECH_EMPTY_REPLY),
        ({"state": "waiting_for_person", "answer": None}, SPEECH_WAITING_FOR_PERSON),
        ({"state": "failed", "answer": None}, SPEECH_TASK_FAILED),
        ({"state": "interrupted", "answer": None}, SPEECH_TASK_FAILED),
        ({"state": "cancelled", "answer": None}, SPEECH_TASK_FAILED),
        # process() carries no satellite: running/queued now poll get_task_result
        # inline (PLAN section 23) and return its answer ("舊答案") instead of
        # the holding phrase.
        ({"state": "running", "answer": None}, "舊答案"),
        ({"state": "queued", "answer": None}, "舊答案"),
        ({"state": "mystery", "answer": None}, SPEECH_EMPTY_REPLY),
    ],
)
async def test_wait_for_task_states(
    hass, patched_client, wait_result, expected, monkeypatch
) -> None:
    """States map to answers or failures; running/queued without a satellite poll inline."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=wait_result)
    await setup_entry(hass, patched_client, client)

    speech, _ = await process(hass, "hi", conversation_id="conv-1")
    assert speech == expected


async def test_default_holding_phrase_when_entry_has_empty_value(
    hass, patched_client, monkeypatch
) -> None:
    """No satellite + running: polls inline to the answer, no holding phrase (T9)."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    client = make_client(
        wait={"state": "running", "answer": None},
        result={"state": "completed", "answer": "輪詢答案", "files": []},
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kitchen",
        data={**ENTRY_DATA, CONF_HOLDING_PHRASE: ""},
        version=1,
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    with patched_client(client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    speech, _ = await process(hass, "hi", conversation_id="conv-1")
    assert speech == "輪詢答案"
    assert speech != DEFAULT_HOLDING_PHRASE
    client.async_get_task_result.assert_awaited_once_with("rcpt-1")


async def test_reply_missing_receipt_is_empty_reply(hass, patched_client) -> None:
    """A reply without taskRef/receipt is treated as an empty answer."""
    client = make_client(start={"taskRef": "task-1"})
    entry = await setup_entry(hass, patched_client, client)
    runtime = hass.data[DOMAIN][entry.entry_id]

    speech, _ = await process(hass, "hi", conversation_id="conv-1")

    assert speech == SPEECH_EMPTY_REPLY
    assert runtime.store.get("conv-1") is None
    client.async_wait_for_task.assert_not_awaited()


async def test_unexpected_exception_never_crashes(hass, patched_client) -> None:
    """An unexpected client bug still returns a spoken error."""
    client = make_client(start=RuntimeError("boom"))
    await setup_entry(hass, patched_client, client)

    speech, _ = await process(hass, "hi", conversation_id="conv-1")
    assert speech == SPEECH_UNKNOWN_ERROR


async def test_multi_entry_entities_are_independent(hass, patched_client) -> None:
    """Two config entries get separate entities and separate agent ids."""
    client_a = make_client()
    client_b = make_client()
    installs = patched_client(client_a)
    installs.start()
    try:
        entry_a = MockConfigEntry(
            domain=DOMAIN, title="Kitchen", entry_id="entry-a", data=dict(ENTRY_DATA)
        )
        entry_a.add_to_hass(hass)
        assert await async_setup_component(hass, "homeassistant", {})
        assert await hass.config_entries.async_setup(entry_a.entry_id)
        client_b_install = patched_client(client_b)
        client_b_install.start()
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
            client_b_install.stop()
    finally:
        installs.stop()

    office_id = "conversation.openbot_conversation_office"
    speech_a, _ = await process(hass, "a", conversation_id="conv-a")
    speech_b, _ = await process(hass, "b", conversation_id="conv-b", entity_id=office_id)
    assert speech_a == "答案"
    assert speech_b == "答案"
    assert client_a.async_start_task.await_args.args[0] == "agent-1"
    assert client_b.async_start_task.await_args.args[0] == "agent-2"
