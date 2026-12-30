"""Tests for the OpenBot Conversation config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPToolError,
    MCPUnavailableError,
)
from custom_components.openbot_conversation.const import (
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    CONF_NAME,
    DEFAULT_GRACE_PERIOD,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
)

USER_INPUT = {
    CONF_NAME: "Kitchen",
    CONF_MCP_URL: "https://openbot.example.test/mcp",
    CONF_API_KEY: "test-secret-key",
    CONF_GRACE_PERIOD: 10,
    CONF_HOLDING_PHRASE: "",
}
AGENTS = {"agent-1": "Kitchen Bot (agent-1)", "agent-2": "Office Bot (agent-2)"}


async def _start_flow(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def test_full_flow_with_agent_dropdown(hass) -> None:
    """Handshake + list_agents -> dropdown -> entry created with defaults."""
    fetch = AsyncMock(return_value=AGENTS)
    result = await _start_flow(hass)
    schema = result["data_schema"].schema
    grace_key = next(key for key in schema if getattr(key, "schema", key) == CONF_GRACE_PERIOD)
    assert grace_key.default() == DEFAULT_GRACE_PERIOD == 10

    with patch(
        "custom_components.openbot_conversation.config_flow.async_fetch_agents",
        fetch,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=USER_INPUT
        )
    fetch.assert_awaited_once_with(hass, "https://openbot.example.test/mcp", "test-secret-key")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "agent"
    agent_schema = result["data_schema"]
    assert agent_schema({CONF_AGENT_ID: "agent-1"}) == {CONF_AGENT_ID: "agent-1"}
    with pytest.raises(vol.Invalid):
        agent_schema({CONF_AGENT_ID: "agent-unknown"})

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_AGENT_ID: "agent-2"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kitchen"
    assert result["data"] == {
        CONF_MCP_URL: "https://openbot.example.test/mcp",
        CONF_API_KEY: "test-secret-key",
        CONF_AGENT_ID: "agent-2",
        CONF_GRACE_PERIOD: 10,
        CONF_HOLDING_PHRASE: DEFAULT_HOLDING_PHRASE,
    }


async def test_custom_holding_phrase_and_grace_kept(hass) -> None:
    """Custom holding phrase and grace period survive the flow."""
    fetch = AsyncMock(return_value=AGENTS)
    result = await _start_flow(hass)
    with patch(
        "custom_components.openbot_conversation.config_flow.async_fetch_agents",
        fetch,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={
                **USER_INPUT,
                CONF_GRACE_PERIOD: 7,
                CONF_HOLDING_PHRASE: "等等，搵緊。",
            },
        )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_AGENT_ID: "agent-1"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_GRACE_PERIOD] == 7
    assert result["data"][CONF_HOLDING_PHRASE] == "等等，搵緊。"


@pytest.mark.parametrize(
    "good_url",
    [
        "https://openbot.example.test/mcp",
        "http://127.0.0.1:28418/mcp",
        "http://localhost:28418/mcp",
        "http://[::1]:28418/mcp",
        "  http://127.0.0.1:28418/mcp  ",
    ],
)
def test_validate_mcp_url_accepts_https_and_loopback_http(good_url) -> None:
    """Public endpoints need https; a loopback relay may use http."""
    from custom_components.openbot_conversation.config_flow import validate_mcp_url

    assert validate_mcp_url(good_url) == good_url.strip()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://openbot.example.test/mcp",
        "https://openbot.example.test/mcp?x=1",
        "https://openbot.example.test/mcp#frag",
        "not a url",
        "https:///mcp",
        "http://192.168.1.10:28418/mcp",
        "http://127.0.0.1.evil.example/mcp",
        "ftp://127.0.0.1/mcp",
    ],
)
async def test_invalid_url_rejected(hass, bad_url) -> None:
    """Non-HTTPS or query URLs show invalid_url and never call OpenBot."""
    fetch = AsyncMock(return_value=AGENTS)
    result = await _start_flow(hass)
    with patch(
        "custom_components.openbot_conversation.config_flow.async_fetch_agents",
        fetch,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={**USER_INPUT, CONF_MCP_URL: bad_url}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {CONF_MCP_URL: "invalid_url"}
    fetch.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (MCPAuthError("HTTP 401"), "invalid_auth"),
        (MCPAuthError("HTTP 403"), "invalid_auth"),
        (MCPToolError("access_denied"), "invalid_auth"),
        (MCPConnectionError("timeout"), "cannot_connect"),
        (MCPUnavailableError("HTTP 503"), "cannot_connect"),
    ],
)
async def test_connection_errors(hass, error, expected) -> None:
    """Handshake failures show explicit errors and create no entry."""
    result = await _start_flow(hass)
    with patch(
        "custom_components.openbot_conversation.config_flow.async_fetch_agents",
        AsyncMock(side_effect=error),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=USER_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": expected}
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.parametrize(
    "fetch_result",
    [
        {},
        MCPToolError("not_found"),
        MCPToolError("operation_failed"),
    ],
)
async def test_manual_agent_fallback(hass, fetch_result) -> None:
    """When list_agents is empty or unusable, the flow asks for an ID."""
    if isinstance(fetch_result, Exception):
        fetch = AsyncMock(side_effect=fetch_result)
    else:
        fetch = AsyncMock(return_value=fetch_result)
    result = await _start_flow(hass)
    with patch(
        "custom_components.openbot_conversation.config_flow.async_fetch_agents",
        fetch,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=USER_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "agent_manual"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_AGENT_ID: "  agent-manual  "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_AGENT_ID] == "agent-manual"


async def test_fetch_agents_against_mock_mcp_server(hass, mcp_server) -> None:
    """The real fetch helper handshakes with the mock MCP endpoint."""
    from custom_components.openbot_conversation.config_flow import async_fetch_agents

    result = await async_fetch_agents(hass, mcp_server.url, "test-secret-key")
    assert result == {"agent-1": "Kitchen (agent-1)"}
    methods = [req[0].get("method") for req in mcp_server.requests]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    # The API key is sent only in the Authorization header.
    assert mcp_server.requests[0][1]["Authorization"] == "Bearer test-secret-key"


async def test_grace_period_out_of_range_rejected(hass) -> None:
    """The schema enforces the 3-60 second range."""
    result = await _start_flow(hass)
    with pytest.raises(vol.Invalid):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={**USER_INPUT, CONF_GRACE_PERIOD: 2}
        )
