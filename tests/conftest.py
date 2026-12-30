"""Shared fixtures for OpenBot Conversation tests."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import aiohttp
import pytest
from aiohttp import web

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components from this repository."""
    yield


class MockMCPServer:
    """Small local MCP Streamable HTTP endpoint for client tests."""

    def __init__(self) -> None:
        self.url = ""
        self.requests: list[tuple[dict[str, Any], Any]] = []
        self.initialize_count = 0
        self.default_session_id = "sess-1"
        self.stateless = False
        self.override = None

    def default_response(
        self, payload: dict[str, Any], headers: Any
    ) -> tuple[int, Any, dict[str, str]]:
        """Return (status, body, headers) for a JSON-RPC message."""
        method = payload.get("method")
        if method == "initialize":
            self.initialize_count += 1
            session_id = self.default_session_id or f"sess-{self.initialize_count}"
            headers = {"Content-Type": "application/json"}
            if not self.stateless:
                headers["Mcp-Session-Id"] = session_id
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "openbot", "version": "test"},
                    },
                },
                headers,
            )
        if method == "notifications/initialized":
            return 202, None, {}
        if method == "tools/call":
            result = self._tool_result(payload["params"]["name"], payload["params"]["arguments"])
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result)}],
                        "structuredContent": result,
                    },
                },
                {"Content-Type": "application/json"},
            )
        return (
            200,
            {
                "jsonrpc": "2.0",
                "id": payload.get("id"),
                "error": {"code": -32601, "message": "Method not found"},
            },
            {"Content-Type": "application/json"},
        )

    @staticmethod
    def _tool_result(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "list_agents":
            return {
                "agents": [
                    {
                        "id": "agent-1",
                        "name": "Kitchen",
                        "title": "Kitchen agent",
                        "description": "",
                        "skills": [],
                        "busy": False,
                        "activeTasks": 0,
                    }
                ]
            }
        if name == "start_task":
            return {"taskRef": "task-1", "receipt": "rcpt-1", "state": "running"}
        if name == "send_task_message":
            return {
                "taskRef": arguments["taskRef"],
                "receipt": "rcpt-2",
                "state": "running",
            }
        if name in ("get_task_result", "wait_for_task"):
            return {
                "receipt": arguments["receipt"],
                "state": "completed",
                "answer": "hello",
                "files": [],
            }
        if name == "close_task":
            return {"taskRef": arguments["taskRef"], "accepted": True}
        return {}

    async def handle(self, request: web.Request) -> web.StreamResponse:
        """Handle one POST /mcp call."""
        payload = await request.json()
        self.requests.append((payload, request.headers))
        response = await self.override(payload, request.headers) if self.override else None
        if response is None:
            status, body, headers = self.default_response(payload, request.headers)
        else:
            status, body, headers = response
        if body is None:
            return web.Response(status=status, headers=headers)
        if isinstance(body, web.StreamResponse):
            return body
        headers = dict(headers or {})
        content_type = headers.pop("Content-Type", "application/json")
        return web.Response(
            text=json.dumps(body),
            status=status,
            headers=headers,
            content_type=content_type,
        )


@pytest.fixture
async def mcp_server(socket_enabled):
    """Start a local mock OpenBot MCP endpoint."""
    server = MockMCPServer()
    app = web.Application()
    app.router.add_post("/mcp", server.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    sockets = site._server.sockets  # noqa: SLF001
    port = sockets[0].getsockname()[1]
    server.url = f"http://127.0.0.1:{port}/mcp"
    yield server
    await runner.cleanup()


@pytest.fixture
async def http_session(socket_enabled):
    """Provide a real aiohttp client session."""
    async with aiohttp.ClientSession() as session:
        yield session
