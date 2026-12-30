"""Config flow for OpenBot Conversation."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import (
    MCPAuthError,
    MCPConnectionError,
    MCPError,
    MCPToolError,
    OpenBotMCPClient,
)
from .const import (
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    CONF_NAME,
    DEFAULT_GRACE_PERIOD,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
    MAX_GRACE_PERIOD,
    MIN_GRACE_PERIOD,
    NAME,
)

_LOGGER = logging.getLogger(__name__)


LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_mcp_url(value: str) -> str:
    """Return the cleaned URL or raise ValueError for an invalid one.

    Public endpoints must be https. A local relay on loopback may use http
    (the real OpenBot local relay is http://127.0.0.1:<port>/mcp).
    """
    url = value.strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    scheme_ok = parsed.scheme == "https" or (parsed.scheme == "http" and host in LOOPBACK_HOSTS)
    if not scheme_ok or not parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError("invalid_url")
    return url


async def async_fetch_agents(hass: HomeAssistant, mcp_url: str, api_key: str) -> dict[str, str]:
    """Handshake with the MCP endpoint and return {agent_id: label}."""
    session = async_get_clientsession(hass)
    client = OpenBotMCPClient(session, mcp_url, api_key)
    try:
        agents = await client.async_list_agents()
    finally:
        await client.async_close()
    options: dict[str, str] = {}
    for agent in agents:
        agent_id = agent.get("id")
        if not isinstance(agent_id, str) or not agent_id:
            continue
        if agent.get("deleting") is True:
            continue
        name = agent.get("name") or agent.get("title") or agent_id
        options[agent_id] = f"{name} ({agent_id})"
    return options


class OpenBotConversationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the OpenBot Conversation config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._user_data: dict[str, Any] = {}
        self._agents: dict[str, str] = {}
        self._agent_id: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow for an existing entry."""
        from .options_flow import OpenBotConversationOptionsFlow

        return OpenBotConversationOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Collect connection details, then handshake and list agents."""
        errors: dict[str, str] = {}
        if user_input is not None:
            agents: dict[str, str] = {}
            try:
                mcp_url = validate_mcp_url(user_input[CONF_MCP_URL])
            except ValueError:
                errors[CONF_MCP_URL] = "invalid_url"
            else:
                try:
                    agents = await async_fetch_agents(self.hass, mcp_url, user_input[CONF_API_KEY])
                except MCPAuthError:
                    errors["base"] = "invalid_auth"
                except MCPToolError as err:
                    if err.code == "access_denied":
                        errors["base"] = "invalid_auth"
                    else:
                        # list_agents not usable with this grant: ask manually.
                        agents = {}
                except (MCPConnectionError, MCPError):
                    errors["base"] = "cannot_connect"
                else:
                    pass
                if not errors:
                    self._user_data = {**user_input, CONF_MCP_URL: mcp_url}
                    self._agents = agents
                    if agents:
                        return await self.async_step_agent()
                    return await self.async_step_agent_manual()

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): str,
                vol.Required(CONF_MCP_URL): str,
                vol.Required(CONF_API_KEY): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_GRACE_PERIOD, default=DEFAULT_GRACE_PERIOD): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_GRACE_PERIOD, max=MAX_GRACE_PERIOD),
                ),
                vol.Optional(CONF_HOLDING_PHRASE, default=""): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_agent(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick one agent from the list_agents result."""
        if user_input is not None:
            self._agent_id = user_input[CONF_AGENT_ID]
            return self._async_create_entry()
        schema = vol.Schema({vol.Required(CONF_AGENT_ID): vol.In(self._agents)})
        return self.async_show_form(step_id="agent", data_schema=schema)

    async def async_step_agent_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Fallback when list_agents returns no agents: type the agent id."""
        if user_input is not None:
            self._agent_id = user_input[CONF_AGENT_ID].strip()
            return self._async_create_entry()
        schema = vol.Schema({vol.Required(CONF_AGENT_ID): str})
        return self.async_show_form(step_id="agent_manual", data_schema=schema)

    def _async_create_entry(self) -> config_entries.ConfigFlowResult:
        holding_phrase = (
            str(self._user_data.get(CONF_HOLDING_PHRASE) or "").strip() or DEFAULT_HOLDING_PHRASE
        )
        data = {
            CONF_MCP_URL: self._user_data[CONF_MCP_URL],
            CONF_API_KEY: self._user_data[CONF_API_KEY],
            CONF_AGENT_ID: self._agent_id,
            CONF_GRACE_PERIOD: int(self._user_data.get(CONF_GRACE_PERIOD, DEFAULT_GRACE_PERIOD)),
            CONF_HOLDING_PHRASE: holding_phrase,
        }
        title = str(self._user_data.get(CONF_NAME) or NAME).strip() or NAME
        return self.async_create_entry(title=title, data=data)
