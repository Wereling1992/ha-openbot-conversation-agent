"""Map OpenBot errors and task results to spoken replies (PLAN section 12)."""

from __future__ import annotations

from typing import Any

from .client import (
    MCPAuthError,
    MCPConnectionError,
    MCPEmptyReplyError,
    MCPError,
    MCPRateLimitError,
    MCPToolError,
    MCPUnavailableError,
)
from .const import (
    FAILED_STATES,
    RUNNING_STATES,
    SPEECH_ACCESS_DENIED,
    SPEECH_AUTH_ERROR,
    SPEECH_BUDGET,
    SPEECH_BUSY,
    SPEECH_CONNECTION_ERROR,
    SPEECH_EMPTY_REPLY,
    SPEECH_NOT_FOUND,
    SPEECH_OUTCOME_UNKNOWN,
    SPEECH_PROVIDER_UNAVAILABLE,
    SPEECH_RATE_LIMIT,
    SPEECH_TASK_FAILED,
    SPEECH_UNAVAILABLE,
    SPEECH_UNKNOWN_ERROR,
    SPEECH_WAITING_FOR_PERSON,
    STATE_COMPLETED,
    STATE_WAITING_FOR_PERSON,
)

_TOOL_ERROR_SPEECH = {
    "provider_unavailable": SPEECH_PROVIDER_UNAVAILABLE,
    "rate_limited": SPEECH_RATE_LIMIT,
    "concurrency_limited": SPEECH_BUSY,
    "budget_limited": SPEECH_BUDGET,
    "outcome_unknown": SPEECH_OUTCOME_UNKNOWN,
    "waiting_for_person": SPEECH_WAITING_FOR_PERSON,
    "not_found": SPEECH_NOT_FOUND,
    "access_denied": SPEECH_ACCESS_DENIED,
}


def speech_for_error(err: MCPError) -> str:
    """Return the spoken reply for a client error."""
    if isinstance(err, MCPAuthError):
        return SPEECH_AUTH_ERROR
    if isinstance(err, MCPRateLimitError):
        return SPEECH_RATE_LIMIT
    if isinstance(err, MCPUnavailableError):
        return SPEECH_UNAVAILABLE
    if isinstance(err, MCPEmptyReplyError):
        return SPEECH_EMPTY_REPLY
    if isinstance(err, MCPConnectionError):
        return SPEECH_CONNECTION_ERROR
    if isinstance(err, MCPToolError):
        return _TOOL_ERROR_SPEECH.get(err.code, SPEECH_UNKNOWN_ERROR)
    return SPEECH_UNKNOWN_ERROR


def speech_for_result(result: dict[str, Any]) -> str | None:
    """Return the spoken reply for a task result, or None while it is still running."""
    state = result.get("state")
    answer = result.get("answer")
    if state == STATE_COMPLETED:
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
        return SPEECH_EMPTY_REPLY
    if state == STATE_WAITING_FOR_PERSON:
        return SPEECH_WAITING_FOR_PERSON
    if state in FAILED_STATES:
        return SPEECH_TASK_FAILED
    if state in RUNNING_STATES:
        return None
    return SPEECH_EMPTY_REPLY
