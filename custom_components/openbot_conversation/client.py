"""Minimal aiohttp JSON-RPC 2.0 client for the OpenBot MCP server.

Only the five task tools plus list_agents are used (PLAN section 9). The
client speaks Streamable HTTP: initialize handshake, Mcp-Session-Id header,
notifications/initialized, and tools/call. No MCP SDK is required.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .const import (
    HEADER_AUTHORIZATION,
    HEADER_PROTOCOL_VERSION,
    HEADER_SESSION_ID,
    HTTP_TIMEOUT,
    MCP_ACCEPT,
    MCP_CLIENT_NAME,
    MCP_CLIENT_VERSION,
    MCP_PROTOCOL_VERSION,
    TOOL_CLOSE_TASK,
    TOOL_GET_TASK_RESULT,
    TOOL_LIST_AGENTS,
    TOOL_SEND_TASK_MESSAGE,
    TOOL_START_TASK,
    TOOL_WAIT_FOR_TASK,
    WAIT_FOR_TASK_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF_BASE = 0.5


class MCPError(Exception):
    """Base class for OpenBot MCP client errors."""


class MCPConnectionError(MCPError):
    """Network error, timeout or malformed HTTP exchange."""


class MCPAuthError(MCPError):
    """HTTP 401/403: the API key is invalid or revoked."""


class MCPUnavailableError(MCPError):
    """HTTP 503: the OpenBot host is asleep or signed out."""


class MCPRateLimitError(MCPError):
    """HTTP 429: too many open requests for this server."""


class MCPEmptyReplyError(MCPError):
    """The server answered without a usable JSON result."""


class MCPToolError(MCPError):
    """A JSON-RPC error or an MCP tool result with isError=true."""

    def __init__(self, code: str, detail: str = "") -> None:
        """Store the tool error code and optional detail text."""
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def _decode_rpc_body(text: str, content_type: str, rpc_id: int) -> dict[str, Any]:
    """Decode a JSON or SSE (text/event-stream) JSON-RPC reply."""
    if "text/event-stream" in content_type.lower():
        messages: list[dict[str, Any]] = []
        data_lines: list[str] = []
        for line in [*text.splitlines(), ""]:
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
                continue
            if line.strip() == "" and data_lines:
                raw = "\n".join(data_lines)
                data_lines = []
                try:
                    decoded = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(decoded, dict):
                    messages.append(decoded)
        for message in messages:
            if message.get("id") == rpc_id:
                return message
        for message in reversed(messages):
            if "result" in message or "error" in message:
                return message
        raise MCPEmptyReplyError("No JSON-RPC response in event stream")
    try:
        decoded = json.loads(text)
    except ValueError as err:
        raise MCPEmptyReplyError("Response is not valid JSON") from err
    if not isinstance(decoded, dict):
        raise MCPEmptyReplyError("Response is not a JSON object")
    return decoded


class OpenBotMCPClient:
    """JSON-RPC client for one OpenBot public HTTPS MCP endpoint."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        api_key: str,
        *,
        timeout: float = HTTP_TIMEOUT,
        max_attempts: int = MAX_ATTEMPTS,
        backoff_base: float = BACKOFF_BASE,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        """Initialise the client; no network call is made until first use."""
        self._session = session
        self._url = url
        self._api_key = api_key
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._max_attempts = max(1, max_attempts)
        self._backoff_base = backoff_base
        self._sleep = sleep
        self._session_id: str | None = None
        self._initialized = False
        self._init_lock = asyncio.Lock()
        self._next_id = 0

    @property
    def session_id(self) -> str | None:
        """Return the current MCP session id, if any."""
        return self._session_id

    async def async_close(self) -> None:
        """Forget the MCP session id. The HTTP session belongs to the caller."""
        self._session_id = None
        self._initialized = False

    def _rpc_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _headers(self, *, with_session: bool) -> dict[str, str]:
        headers = {
            HEADER_AUTHORIZATION: f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": MCP_ACCEPT,
        }
        if with_session and self._session_id:
            headers[HEADER_SESSION_ID] = self._session_id
            headers[HEADER_PROTOCOL_VERSION] = MCP_PROTOCOL_VERSION
        return headers

    async def _post_raw(
        self, payload: dict[str, Any], *, with_session: bool
    ) -> tuple[int, str, str, aiohttp.CIMultiDictProxy[str]]:
        try:
            async with self._session.post(
                self._url,
                json=payload,
                headers=self._headers(with_session=with_session),
                timeout=self._timeout,
            ) as response:
                body = await response.text()
                return (
                    response.status,
                    body,
                    response.headers.get("Content-Type", ""),
                    response.headers,
                )
        except (TimeoutError, aiohttp.ClientError, OSError) as err:
            raise MCPConnectionError(str(err)) from err

    async def _post_rpc(
        self, payload: dict[str, Any], *, allow_reinit: bool = True
    ) -> tuple[dict[str, Any], aiohttp.CIMultiDictProxy[str]]:
        """POST a JSON-RPC message; retry network/5xx/429, re-init on 404."""
        rpc_id = payload.get("id")
        attempt = 0
        reinitialized = False
        while True:
            try:
                status, body, content_type, headers = await self._post_raw(
                    payload, with_session=True
                )
            except MCPConnectionError:
                if attempt + 1 >= self._max_attempts:
                    raise
                await self._sleep(self._backoff_base * (2**attempt))
                attempt += 1
                continue

            if status in (401, 403):
                raise MCPAuthError(f"HTTP {status}")
            if status == 404 and allow_reinit and not reinitialized:
                # Session expired: clear it, initialize again, retry once.
                self._session_id = None
                self._initialized = False
                await self._async_initialize()
                reinitialized = True
                continue
            if status == 429 or status >= 500:
                if attempt + 1 >= self._max_attempts:
                    if status == 503:
                        raise MCPUnavailableError("HTTP 503")
                    if status == 429:
                        raise MCPRateLimitError("HTTP 429")
                    raise MCPConnectionError(f"HTTP {status}")
                await self._sleep(self._backoff_base * (2**attempt))
                attempt += 1
                continue
            if status >= 400 or status < 200:
                raise MCPConnectionError(f"Unexpected HTTP {status}")

            if rpc_id is None:
                return {}, headers
            return _decode_rpc_body(body, content_type, rpc_id), headers

    async def _async_initialize(self) -> None:
        async with self._init_lock:
            payload = {
                "jsonrpc": "2.0",
                "id": self._rpc_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {
                        "name": MCP_CLIENT_NAME,
                        "version": MCP_CLIENT_VERSION,
                    },
                },
            }
            message, headers = await self._post_rpc(payload, allow_reinit=False)
            if "error" in message:
                error = message["error"] or {}
                raise MCPToolError(
                    str(error.get("code", "initialize_failed")),
                    str(error.get("message", "")),
                )
            # Servers may be stateless and omit Mcp-Session-Id; keep working without one.
            self._session_id = headers.get(HEADER_SESSION_ID) or None
            notification = {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            }
            status, _, _, _ = await self._async_post_notification(notification)
            if status in (401, 403):
                self._session_id = None
                raise MCPAuthError(f"HTTP {status}")
            if status >= 400:
                self._session_id = None
                raise MCPConnectionError(f"Initialized notification HTTP {status}")
            self._initialized = True

    async def _async_post_notification(
        self, payload: dict[str, Any]
    ) -> tuple[int, str, str, aiohttp.CIMultiDictProxy[str]]:
        last_error: MCPConnectionError | None = None
        for attempt in range(self._max_attempts):
            try:
                return await self._post_raw(payload, with_session=True)
            except MCPConnectionError as err:
                last_error = err
                if attempt + 1 < self._max_attempts:
                    await self._sleep(self._backoff_base * (2**attempt))
        assert last_error is not None
        raise last_error

    async def async_ensure_session(self) -> None:
        """Run the initialize handshake when it has not succeeded yet."""
        if not self._initialized:
            await self._async_initialize()

    async def async_call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call one MCP tool and return its structuredContent object."""
        await self.async_ensure_session()
        payload = {
            "jsonrpc": "2.0",
            "id": self._rpc_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        message, _ = await self._post_rpc(payload)
        if "error" in message:
            error = message["error"] or {}
            raise MCPToolError(str(error.get("code", "rpc_error")), str(error.get("message", "")))
        result = message.get("result")
        if not isinstance(result, dict):
            raise MCPEmptyReplyError("Missing result object")
        if result.get("isError"):
            texts = [
                str(item.get("text", ""))
                for item in result.get("content", [])
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            code = texts[0] if texts and texts[0] else "operation_failed"
            detail = " ".join(text for text in texts[1:] if text)
            raise MCPToolError(code, detail)
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        texts = [
            str(item.get("text", ""))
            for item in result.get("content", [])
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        if not texts:
            raise MCPEmptyReplyError("Empty tool result")
        try:
            parsed = json.loads(texts[0])
        except ValueError as err:
            raise MCPEmptyReplyError("Tool result text is not valid JSON") from err
        if not isinstance(parsed, dict):
            raise MCPEmptyReplyError("Tool result is not an object")
        return parsed

    async def async_list_agents(self) -> list[dict[str, Any]]:
        """Return the agents this API key may use."""
        result = await self.async_call_tool(TOOL_LIST_AGENTS, {})
        agents = result.get("agents", [])
        return [item for item in agents if isinstance(item, dict)]

    async def async_start_task(self, agent_id: str, text: str, request_id: str) -> dict[str, Any]:
        """Start a new task on one agent."""
        return await self.async_call_tool(
            TOOL_START_TASK,
            {"agentId": agent_id, "text": text, "requestId": request_id},
        )

    async def async_send_task_message(
        self, task_ref: str, text: str, request_id: str
    ) -> dict[str, Any]:
        """Continue an existing task with a new requestId."""
        return await self.async_call_tool(
            TOOL_SEND_TASK_MESSAGE,
            {"taskRef": task_ref, "text": text, "requestId": request_id},
        )

    async def async_get_task_result(self, receipt: str) -> dict[str, Any]:
        """Read the state and final answer for a receipt."""
        return await self.async_call_tool(TOOL_GET_TASK_RESULT, {"receipt": receipt})

    async def async_wait_for_task(
        self, receipt: str, seconds: int = WAIT_FOR_TASK_SECONDS
    ) -> dict[str, Any]:
        """Wait up to `seconds` (1-25) for a final answer."""
        return await self.async_call_tool(
            TOOL_WAIT_FOR_TASK, {"receipt": receipt, "seconds": seconds}
        )

    async def async_close_task(self, task_ref: str) -> dict[str, Any]:
        """Stop and close a task in OpenBot."""
        return await self.async_call_tool(TOOL_CLOSE_TASK, {"taskRef": task_ref})
