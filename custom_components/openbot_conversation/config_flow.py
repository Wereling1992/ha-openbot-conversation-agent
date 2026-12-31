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
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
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
AGENT_SEARCH_FIELD = "agent_search"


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


def format_agent_choices(agents: dict[str, str]) -> str:
    """Human-readable list of available OpenBot agents for descriptions."""
    if not agents:
        return "(none)"
    return "\n".join(f"- {label}" for label in agents.values())


def _agent_options(agents: dict[str, str]) -> list[SelectOptionDict]:
    return [{"value": agent_id, "label": label} for agent_id, label in agents.items()]


def _agent_selector(agents: dict[str, str]) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(options=_agent_options(agents), mode=SelectSelectorMode.DROPDOWN)
    )


class OpenBotConversationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the OpenBot Conversation config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        self._user_data: dict[str, Any] = {}
        self._agents: dict[str, str] = {}
        self._matches: dict[str, str] = {}
        self._agent_id: str | None = None
        self._test_ok: bool | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow for an existing entry."""
        from .options_flow import OpenBotConversationOptionsFlow

        return OpenBotConversationOptionsFlow()

    async def _async_probe(
        self, mcp_url: str, api_key: str
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Test the connection and list agents; return (errors, agents)."""
        try:
            agents = await async_fetch_agents(self.hass, mcp_url, api_key)
        except MCPAuthError:
            return {"base": "invalid_auth"}, {}
        except MCPToolError as err:
            if err.code == "access_denied":
                return {"base": "invalid_auth"}, {}
            # list_agents not usable with this grant: ask for the agent id manually.
            return {}, {}
        except (MCPConnectionError, MCPError):
            return {"base": "cannot_connect"}, {}
        return {}, agents

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Collect connection details, then handshake and list agents."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                mcp_url = validate_mcp_url(user_input[CONF_MCP_URL])
            except ValueError:
                errors[CONF_MCP_URL] = "invalid_url"
            else:
                errors, agents = await self._async_probe(mcp_url, user_input[CONF_API_KEY])
                if not errors:
                    self._user_data = {**user_input, CONF_MCP_URL: mcp_url}
                    self._agents = agents
                    if agents:
                        return await self.async_step_connection()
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

    async def async_step_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Offer a Test connection button before choosing an agent (E3)."""
        return self.async_show_menu(
            step_id="connection",
            menu_options=["test_connection", "continue_setup"],
            description_placeholders={"available_agents": format_agent_choices(self._agents)},
        )

    async def async_step_test_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Run the connection test again and show the available agents (E3)."""
        if user_input is not None and self._test_ok:
            return await self.async_step_agent_menu()
        errors, agents = await self._async_probe(
            self._user_data[CONF_MCP_URL], self._user_data[CONF_API_KEY]
        )
        if agents:
            self._agents = agents
        self._test_ok = not errors
        return self.async_show_form(
            step_id="test_connection",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "connection_status": "OK" if not errors else "failed",
                "available_agents": format_agent_choices(self._agents),
            },
        )

    async def async_step_continue_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Move on to picking an agent after a successful probe."""
        if not self._agents:
            return await self.async_step_agent_manual()
        return await self.async_step_agent_menu()

    async def async_step_agent_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Choose how to pick an agent: list, search or manual id (E3)."""
        return self.async_show_menu(
            step_id="agent_menu",
            menu_options=["agent_pick", "agent_search", "agent_manual"],
            description_placeholders={"available_agents": format_agent_choices(self._agents)},
        )

    async def async_step_agent_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick one agent from the list_agents result."""
        if user_input is not None:
            self._agent_id = user_input[CONF_AGENT_ID]
            return self._async_create_entry()
        schema = vol.Schema({vol.Required(CONF_AGENT_ID): _agent_selector(self._agents)})
        return self.async_show_form(step_id="agent_pick", data_schema=schema)

    async def async_step_agent_search(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Search the agent list by name or id (E3)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            query = str(user_input.get(AGENT_SEARCH_FIELD) or "").strip().lower()
            self._matches = {
                agent_id: label
                for agent_id, label in self._agents.items()
                if query in agent_id.lower() or query in label.lower()
            }
            if self._matches:
                return await self.async_step_agent_search_pick()
            errors[AGENT_SEARCH_FIELD] = "no_agents_match"
        schema = vol.Schema({vol.Required(AGENT_SEARCH_FIELD, default=""): str})
        return self.async_show_form(step_id="agent_search", data_schema=schema, errors=errors)

    async def async_step_agent_search_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pick one agent from the search matches."""
        if user_input is not None:
            self._agent_id = user_input[CONF_AGENT_ID]
            return self._async_create_entry()
        schema = vol.Schema({vol.Required(CONF_AGENT_ID): _agent_selector(self._matches)})
        return self.async_show_form(
            step_id="agent_search_pick",
            data_schema=schema,
            description_placeholders={
                "matches_count": str(len(self._matches)),
                "available_agents": format_agent_choices(self._matches),
            },
        )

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
