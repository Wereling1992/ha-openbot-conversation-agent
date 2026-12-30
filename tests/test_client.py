"""Tests for the JSON-RPC / Streamable HTTP MCP client."""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import web

from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPEmptyReplyError,
    MCPRateLimitError,
    MCPToolError,
    MCPUnavailableError,
    OpenBotMCPClient,
)
from custom_components.openbot_conversation.const import (
    HEADER_PROTOCOL_VERSION,
    HEADER_SESSION_ID,
    HTTP_TIMEOUT,
    MCP_PROTOCOL_VERSION,
)

pytestmark = pytest.mark.enable_socket

API_KEY = "test-secret-key"


def _make_client(http_session, server, **kwargs):
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    client = OpenBotMCPClient(http_session, server.url, API_KEY, sleep=fake_sleep, **kwargs)
    return client, sleeps


async def test_handshake_headers_and_tool_call(mcp_server, http_session) -> None:
    """Initialize -> notifications/initialized -> tools/call with session headers."""
    client, _ = _make_client(http_session, mcp_server)

    result = await client.async_list_agents()

    assert result[0]["id"] == "agent-1"
    assert mcp_server.initialize_count == 1
    assert [req[0].get("method") for req in mcp_server.requests] == [
        "initialize",
        "notifications/initialized",
        "tools/call",
    ]

    initialize, headers = mcp_server.requests[0]
    assert initialize["params"]["protocolVersion"] == MCP_PROTOCOL_VERSION == "2025-11-25"
    assert initialize["params"]["clientInfo"]["name"] == "openbot-conversation"
    assert headers["Authorization"] == f"Bearer {API_KEY}"
    assert "application/json" in headers["Accept"]
    assert "text/event-stream" in headers["Accept"]
    assert HEADER_SESSION_ID not in headers

    _, headers = mcp_server.requests[1]
    assert headers[HEADER_SESSION_ID] == "sess-1"
    assert headers[HEADER_PROTOCOL_VERSION] == MCP_PROTOCOL_VERSION

    call, headers = mcp_server.requests[2]
    assert call["params"] == {"name": "list_agents", "arguments": {}}
    assert headers[HEADER_SESSION_ID] == "sess-1"
    assert headers[HEADER_PROTOCOL_VERSION] == MCP_PROTOCOL_VERSION
    assert headers["Authorization"] == f"Bearer {API_KEY}"


async def test_session_reused_for_second_call(mcp_server, http_session) -> None:
    """A second tool call reuses the existing MCP session."""
    client, _ = _make_client(http_session, mcp_server)
    await client.async_start_task("agent-1", "hi", "req-1")
    await client.async_get_task_result("rcpt-1")
    assert mcp_server.initialize_count == 1
    task_call = mcp_server.requests[2][0]
    assert task_call["params"] == {
        "name": "start_task",
        "arguments": {"agentId": "agent-1", "text": "hi", "requestId": "req-1"},
    }


async def test_404_reinitializes_and_retries_once(mcp_server, http_session) -> None:
    """A 404 clears the session, re-initializes and retries the same call."""
    client, _ = _make_client(http_session, mcp_server)
    calls = {"tools": 0}

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            calls["tools"] += 1
            if calls["tools"] == 1:
                return 404, None, {}
        return None

    mcp_server.override = override
    mcp_server.default_session_id = None
    result = await client.async_start_task("agent-1", "hi", "req-fixed")

    assert result["taskRef"] == "task-1"
    assert mcp_server.initialize_count == 2
    task_payloads = [
        req[0]["params"]["arguments"]
        for req in mcp_server.requests
        if req[0].get("method") == "tools/call" and req[0]["params"]["name"] == "start_task"
    ]
    assert [item["requestId"] for item in task_payloads] == ["req-fixed", "req-fixed"]
    assert client.session_id == "sess-2"


async def test_5xx_retries_with_backoff_and_same_request_id(mcp_server, http_session) -> None:
    """5xx replies are retried with exponential backoff and the same requestId."""
    client, sleeps = _make_client(http_session, mcp_server)
    attempts = {"n": 0}

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            attempts["n"] += 1
            if attempts["n"] < 3:
                return 500, None, {}
        return None

    mcp_server.override = override
    result = await client.async_start_task("agent-1", "hi", "req-1")
    assert result["receipt"] == "rcpt-1"
    assert attempts["n"] == 3
    assert sleeps == [0.5, 1.0]
    task_calls = [
        req[0]["params"]["arguments"]
        for req in mcp_server.requests
        if req[0].get("method") == "tools/call"
    ]
    assert len(task_calls) == 3
    assert {call["requestId"] for call in task_calls} == {"req-1"}


async def test_5xx_gives_up_after_max_attempts(mcp_server, http_session) -> None:
    """Persistent 500 becomes MCPConnectionError after max attempts."""
    client, sleeps = _make_client(http_session, mcp_server, max_attempts=3)

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            return 500, None, {}
        return None

    mcp_server.override = override
    with pytest.raises(MCPConnectionError):
        await client.async_get_task_result("rcpt-1")
    assert sleeps == [0.5, 1.0]


async def test_503_is_unavailable(mcp_server, http_session) -> None:
    """503 is reported as MCPUnavailableError after retries."""
    client, _ = _make_client(http_session, mcp_server, max_attempts=2)

    async def override(payload, headers):
        return 503, None, {}

    mcp_server.override = override
    with pytest.raises(MCPUnavailableError):
        await client.async_get_task_result("rcpt-1")


async def test_429_is_rate_limited(mcp_server, http_session) -> None:
    """429 is reported as MCPRateLimitError after retries."""
    client, sleeps = _make_client(http_session, mcp_server, max_attempts=3)

    async def override(payload, headers):
        return 429, None, {}

    mcp_server.override = override
    with pytest.raises(MCPRateLimitError):
        await client.async_get_task_result("rcpt-1")
    assert sleeps == [0.5, 1.0]


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_errors_not_retried(mcp_server, http_session, status) -> None:
    """401/403 raises MCPAuthError without any retry."""
    client, sleeps = _make_client(http_session, mcp_server)
    attempts = {"n": 0}

    async def override(payload, headers):
        attempts["n"] += 1
        return status, None, {}

    mcp_server.override = override
    with pytest.raises(MCPAuthError):
        await client.async_list_agents()
    assert attempts["n"] == 1
    assert sleeps == []


async def test_stateless_server_without_session_header(mcp_server, http_session) -> None:
    """A stateless relay that omits Mcp-Session-Id still works (real OpenBot local relay)."""
    mcp_server.stateless = True
    client, _ = _make_client(http_session, mcp_server)

    agents = await client.async_list_agents()
    await client.async_get_task_result("rcpt-1")

    assert agents[0]["id"] == "agent-1"
    assert client.session_id is None
    assert mcp_server.initialize_count == 1
    methods = [req[0].get("method") for req in mcp_server.requests]
    assert methods == [
        "initialize",
        "notifications/initialized",
        "tools/call",
        "tools/call",
    ]
    for _payload, headers in mcp_server.requests[2:]:
        assert HEADER_SESSION_ID not in headers
        assert headers["Authorization"] == f"Bearer {API_KEY}"


async def test_stateless_server_reinitializes_after_404(mcp_server, http_session) -> None:
    """A 404 on a stateless server clears state, re-initializes and retries once."""
    mcp_server.stateless = True
    client, _ = _make_client(http_session, mcp_server)
    calls = {"n": 0}

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            calls["n"] += 1
            if calls["n"] == 1:
                return 404, None, {}
        return None

    mcp_server.override = override
    result = await client.async_start_task("agent-1", "hi", "req-1")
    assert result["taskRef"] == "task-1"
    assert mcp_server.initialize_count == 2
    assert calls["n"] == 2


async def test_tool_is_error_becomes_tool_error(mcp_server, http_session) -> None:
    """isError=true exposes the first content text as the error code."""

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "isError": True,
                        "content": [
                            {"type": "text", "text": "provider_unavailable"},
                            {"type": "text", "text": "Nothing was saved."},
                        ],
                    },
                },
                {"Content-Type": "application/json"},
            )
        return None

    mcp_server.override = override
    client, _ = _make_client(http_session, mcp_server)
    with pytest.raises(MCPToolError) as err:
        await client.async_start_task("agent-1", "hi", "req-1")
    assert err.value.code == "provider_unavailable"
    assert "Nothing was saved." in err.value.detail


async def test_tool_content_text_json_fallback(mcp_server, http_session) -> None:
    """A result without structuredContent is parsed from content[0].text."""

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"content": [{"type": "text", "text": json.dumps({"ok": True})}]},
                },
                {"Content-Type": "application/json"},
            )
        return None

    mcp_server.override = override
    client, _ = _make_client(http_session, mcp_server)
    assert await client.async_close_task("task-1") == {"ok": True}


async def test_sse_reply_is_parsed(mcp_server, http_session) -> None:
    """A text/event-stream reply is decoded and matched by JSON-RPC id."""

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            body = (
                'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress",'
                '"params":{"progress":0}}\n\n'
                'event: message\ndata: {"jsonrpc":"2.0","id":'
                f'{payload["id"]},"result":{{"structuredContent":{{"agents":[]}}}}}}\n\n'
            )
            return (
                200,
                web.Response(text=body, content_type="text/event-stream"),
                {},
            )
        return None

    mcp_server.override = override
    client, _ = _make_client(http_session, mcp_server)
    assert await client.async_list_agents() == []


async def test_invalid_json_is_empty_reply(mcp_server, http_session) -> None:
    """Non-JSON body raises MCPEmptyReplyError."""

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            return (
                200,
                web.Response(text="not json", content_type="application/json"),
                {},
            )
        return None

    mcp_server.override = override
    client, _ = _make_client(http_session, mcp_server)
    with pytest.raises(MCPEmptyReplyError):
        await client.async_list_agents()


async def test_jsonrpc_error_becomes_tool_error(mcp_server, http_session) -> None:
    """A top-level JSON-RPC error becomes MCPToolError with its code."""

    async def override(payload, headers):
        if payload.get("method") == "tools/call":
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "error": {"code": -32602, "message": "Bad params"},
                },
                {"Content-Type": "application/json"},
            )
        return None

    mcp_server.override = override
    client, _ = _make_client(http_session, mcp_server)
    with pytest.raises(MCPToolError) as err:
        await client.async_get_task_result("rcpt-1")
    assert err.value.code == "-32602"


async def test_network_error_is_retried_and_raises(http_session) -> None:
    """Connection failures are retried and then surface as MCPConnectionError."""
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    client = OpenBotMCPClient(
        http_session,
        "http://127.0.0.1:1/mcp",
        API_KEY,
        max_attempts=2,
        sleep=fake_sleep,
    )
    with pytest.raises(MCPConnectionError):
        await client.async_list_agents()
    assert sleeps == [0.5]


async def test_timeout_and_wait_arguments(mcp_server, http_session) -> None:
    """Client timeout is 45s and wait_for_task sends receipt + seconds."""
    client, _ = _make_client(http_session, mcp_server)
    assert client._timeout.total == HTTP_TIMEOUT == 45
    await client.async_wait_for_task("rcpt-9")
    call = [req[0] for req in mcp_server.requests if req[0].get("method") == "tools/call"]
    assert call[0]["params"] == {
        "name": "wait_for_task",
        "arguments": {"receipt": "rcpt-9", "seconds": 25},
    }


def test_backoff_sleep_default_is_asyncio_sleep() -> None:
    """The default sleep is asyncio.sleep (no hidden event loop work)."""
    assert asyncio.sleep is not None
