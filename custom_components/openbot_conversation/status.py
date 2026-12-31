"""Per-entry progress state behind the companion sensor (PLAN section 24, E2)."""

from __future__ import annotations

from collections.abc import Callable

from .const import STATUS_DONE, STATUS_IDLE, STATUS_WAITING
from .speech import is_error_speech


class OpenBotStatus:
    """Small observable state machine: idle -> waiting -> done -> idle."""

    def __init__(self) -> None:
        """Start idle with no reply yet."""
        self.state = STATUS_IDLE
        self.last_reply: str | None = None
        self._listeners: list[Callable[[], None]] = []

    def add_listener(self, listener: Callable[[], None]) -> None:
        """Register a callback fired on every state change."""
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[], None]) -> None:
        """Unregister a state change callback."""
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def set_idle(self) -> None:
        """Mark the entry idle without touching the last reply."""
        if self.state != STATUS_IDLE:
            self.state = STATUS_IDLE
            self._notify()

    def set_waiting(self) -> None:
        """Mark a request as in flight (grace period, background or inline poll)."""
        if self.state != STATUS_WAITING:
            self.state = STATUS_WAITING
            self._notify()

    def finish(self, speech: str) -> None:
        """Record a terminal reply: failures go idle, outcomes go done."""
        if is_error_speech(speech):
            self.set_idle()
            return
        self.last_reply = speech
        self.state = STATUS_DONE
        self._notify()
