"""Options flow for OpenBot Conversation (grace period, holding phrase, agent)."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .client import MCPError
from .config_flow import async_fetch_agents
from .const import (
    CONF_AGENT_ID,
    CONF_API_KEY,
    CONF_FALLBACK_SATELLITE,
    CONF_GRACE_PERIOD,
    CONF_HOLDING_PHRASE,
    CONF_MCP_URL,
    DEFAULT_HOLDING_PHRASE,
    DOMAIN,
    MAX_GRACE_PERIOD,
    MIN_GRACE_PERIOD,
)

_LOGGER = logging.getLogger(__name__)


class OpenBotConversationOptionsFlow(config_entries.OptionsFlowWithReload):
    """Edit options without removing the config entry; saves trigger a reload."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Show and save the options form."""
        entry = self.config_entry
        current = {**entry.data, **entry.options}

        if user_input is not None:
            options: dict[str, Any] = {
                CONF_GRACE_PERIOD: int(user_input[CONF_GRACE_PERIOD]),
                CONF_HOLDING_PHRASE: str(user_input.get(CONF_HOLDING_PHRASE) or "").strip()
                or DEFAULT_HOLDING_PHRASE,
                CONF_AGENT_ID: str(user_input[CONF_AGENT_ID]).strip(),
            }
            fallback = user_input.get(CONF_FALLBACK_SATELLITE)
            if fallback:
                options[CONF_FALLBACK_SATELLITE] = fallback
            if options[CONF_AGENT_ID] != current[CONF_AGENT_ID]:
                # Old taskRefs belong to the old agent: start fresh on the new one.
                self._forget_entry_sessions(entry.entry_id)
            return self.async_create_entry(title="", data=options)

        agents: dict[str, str] = {}
        try:
            agents = await async_fetch_agents(
                self.hass, entry.data[CONF_MCP_URL], entry.data[CONF_API_KEY]
            )
        except MCPError as err:
            _LOGGER.warning("Could not list OpenBot agents for options: %s", err)

        suggested = {"suggested_value": current.get(CONF_AGENT_ID)}
        agent_selector: Any = vol.In(agents) if agents else str
        schema = vol.Schema(
            {
                vol.Required(CONF_AGENT_ID, description=suggested): agent_selector,
                vol.Required(
                    CONF_GRACE_PERIOD, default=current.get(CONF_GRACE_PERIOD, 10)
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_GRACE_PERIOD, max=MAX_GRACE_PERIOD),
                ),
                vol.Required(
                    CONF_HOLDING_PHRASE,
                    default=current.get(CONF_HOLDING_PHRASE, DEFAULT_HOLDING_PHRASE),
                ): str,
                vol.Optional(
                    CONF_FALLBACK_SATELLITE,
                    description={"suggested_value": current.get(CONF_FALLBACK_SATELLITE) or None},
                ): vol.Any(
                    None, "", EntitySelector(EntitySelectorConfig(domain="assist_satellite"))
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    def _forget_entry_sessions(self, entry_id: str) -> None:
        """Drop stored taskRefs for this entry after its agent changed."""
        runtime = self.hass.data.get(DOMAIN, {}).get(entry_id)
        if runtime is None:
            return
        for conversation_id, _record in runtime.store.sessions_for_entry(entry_id):
            runtime.store.async_remove(conversation_id)
