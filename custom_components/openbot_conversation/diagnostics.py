"""Diagnostics support for OpenBot Conversation (PLAN section 24, E9)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_API_KEY,
    CONF_MCP_URL,
    DOMAIN,
    MCP_CLIENT_VERSION,
)

TO_REDACT = {CONF_API_KEY}
REDACTED = "**REDACTED**"


def redact_url(value: str) -> str:
    """Strip any userinfo (user:password@) from an MCP URL."""
    try:
        parts = urlsplit(value)
        if parts.username is None and parts.password is None:
            return value
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        netloc = f"{host}:{parts.port}" if parts.port else host
        return urlunsplit(parts._replace(netloc=netloc))
    except ValueError:
        return REDACTED


def _scrub(value: Any, secret: str) -> Any:
    """Replace any accidental occurrence of the API key inside diagnostics data."""
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, REDACTED)
    if isinstance(value, dict):
        return {key: _scrub(item, secret) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, secret) for item in value]
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted config entry diagnostics."""
    secret = str(entry.data.get(CONF_API_KEY) or "")
    data = async_redact_data(dict(entry.data), TO_REDACT)
    if isinstance(data.get(CONF_MCP_URL), str):
        data[CONF_MCP_URL] = redact_url(data[CONF_MCP_URL])
    options = async_redact_data(dict(entry.options), TO_REDACT)

    runtime = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    runtime_info: dict[str, Any] | None = None
    if runtime is not None:
        task = runtime.defer_task
        runtime_info = {
            "status": runtime.status.state,
            "last_reply": runtime.status.last_reply,
            "has_deferred_job": bool(task is not None and not task.done()),
            "session_count": len(runtime.store.sessions_for_entry(entry.entry_id)),
        }

    diagnostics: dict[str, Any] = {
        "version": MCP_CLIENT_VERSION,
        "entry": {"data": data, "options": options},
        "runtime": runtime_info,
    }
    return _scrub(diagnostics, secret)
