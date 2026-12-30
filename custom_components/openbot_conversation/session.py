"""Persistent conversation_id -> taskRef storage (HA .storage, TTL 5 min)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import SESSION_TTL, STORAGE_KEY, STORAGE_SAVE_DELAY, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class SessionRecord:
    """One conversation mapped to an OpenBot task."""

    task_ref: str
    receipt: str
    updated_at: float
    entry_id: str | None = None


class SessionStore:
    """Store conversations in HA .storage with a 5 minute TTL.

    Data layout (PLAN section 10):
        {"version": 1, "sessions": {<conversation_id>: {...}}}
    Each session also stores the owning entry_id (additive field) so the
    close_task service can find the right tasks when several entries exist.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        ttl: float = SESSION_TTL,
        now: Callable[[], float] = time.time,
        save_delay: float = STORAGE_SAVE_DELAY,
    ) -> None:
        """Initialise the store wrapper."""
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._ttl = ttl
        self._now = now
        self._save_delay = save_delay
        self._sessions: dict[str, dict[str, Any]] = {}
        self._dirty = False

    async def async_load(self) -> None:
        """Load sessions from disk."""
        data = await self._store.async_load() or {}
        sessions = data.get("sessions") if isinstance(data, dict) else None
        self._sessions = {}
        if isinstance(sessions, dict):
            for key, value in sessions.items():
                if (
                    isinstance(key, str)
                    and isinstance(value, dict)
                    and isinstance(value.get("task_ref"), str)
                    and isinstance(value.get("receipt"), str)
                    and isinstance(value.get("updated_at"), (int, float))
                ):
                    record: dict[str, Any] = {
                        "task_ref": value["task_ref"],
                        "receipt": value["receipt"],
                        "updated_at": float(value["updated_at"]),
                    }
                    if isinstance(value.get("entry_id"), str):
                        record["entry_id"] = value["entry_id"]
                    self._sessions[key] = record
        if self._purge_expired():
            self._schedule_save()

    def _data(self) -> dict[str, Any]:
        self._purge_expired()
        return {
            "version": STORAGE_VERSION,
            "sessions": {key: dict(value) for key, value in self._sessions.items()},
        }

    def _purge_expired(self, now: float | None = None) -> bool:
        current = self._now() if now is None else now
        expired = [
            key
            for key, value in self._sessions.items()
            if current - value["updated_at"] > self._ttl
        ]
        for key in expired:
            del self._sessions[key]
        return bool(expired)

    def _schedule_save(self) -> None:
        self._dirty = True
        self._store.async_delay_save(self._data, self._save_delay)

    async def async_flush(self) -> None:
        """Write pending changes to disk immediately."""
        if not self._dirty:
            return
        await self._store.async_save(self._data())
        self._dirty = False

    def get(self, conversation_id: str, now: float | None = None) -> SessionRecord | None:
        """Return the live session for a conversation, or None when expired."""
        value = self._sessions.get(conversation_id)
        if value is None:
            return None
        current = self._now() if now is None else now
        if current - value["updated_at"] > self._ttl:
            del self._sessions[conversation_id]
            self._schedule_save()
            return None
        return SessionRecord(
            task_ref=value["task_ref"],
            receipt=value["receipt"],
            updated_at=value["updated_at"],
            entry_id=value.get("entry_id"),
        )

    def async_set(
        self,
        conversation_id: str,
        task_ref: str,
        receipt: str,
        *,
        entry_id: str | None = None,
        now: float | None = None,
    ) -> None:
        """Create or refresh a session after a message was accepted."""
        record: dict[str, Any] = {
            "task_ref": task_ref,
            "receipt": receipt,
            "updated_at": self._now() if now is None else now,
        }
        if entry_id is not None:
            record["entry_id"] = entry_id
        self._sessions[conversation_id] = record
        self._purge_expired()
        self._schedule_save()

    def async_remove(self, conversation_id: str) -> None:
        """Forget one conversation."""
        if self._sessions.pop(conversation_id, None) is not None:
            self._schedule_save()

    def sessions_for_entry(self, entry_id: str) -> list[tuple[str, SessionRecord]]:
        """Return live (conversation_id, record) pairs owned by one entry."""
        self._purge_expired()
        return [
            (
                conversation_id,
                SessionRecord(
                    task_ref=value["task_ref"],
                    receipt=value["receipt"],
                    updated_at=value["updated_at"],
                    entry_id=value.get("entry_id"),
                ),
            )
            for conversation_id, value in self._sessions.items()
            if value.get("entry_id") == entry_id
        ]
