"""Map OpenBot errors and task results to spoken replies (PLAN sections 12 and 24).

Replies are localised from ``user_input.language`` (E4): zh-HK (default),
zh-TW and en. The zh-HK strings are the constants in const.py.
"""

from __future__ import annotations

from typing import Any, Final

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
    DEFAULT_LANGUAGE,
    FAILED_STATES,
    RUNNING_STATES,
    SPEECH_ACCESS_DENIED,
    SPEECH_AGENT_BUSY,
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
    SPEECH_TIMEOUT_ANNOUNCE,
    SPEECH_UNAVAILABLE,
    SPEECH_UNKNOWN_ERROR,
    SPEECH_WAITING_FOR_PERSON,
    STATE_COMPLETED,
    STATE_WAITING_FOR_PERSON,
)

SUPPORTED_LANGUAGES: Final = ("zh-HK", "zh-TW", "en")

_MESSAGES: Final[dict[str, dict[str, str]]] = {
    "auth_error": {
        "zh-HK": SPEECH_AUTH_ERROR,
        "zh-TW": "OpenBot 連線不到，請檢查設定",
        "en": "OpenBot could not be reached, check the settings",
    },
    "connection_error": {
        "zh-HK": SPEECH_CONNECTION_ERROR,
        "zh-TW": "OpenBot 連線不到，請檢查設定",
        "en": "OpenBot could not be reached, check the settings",
    },
    "rate_limit": {
        "zh-HK": SPEECH_RATE_LIMIT,
        "zh-TW": "已達 OpenBot 每小時 30 條訊息上限，請稍後再試",
        "en": "Reached OpenBot's limit of 30 messages per hour, try again later",
    },
    "busy": {
        "zh-HK": SPEECH_BUSY,
        "zh-TW": "OpenBot 現在太多工作進行中，請稍後再試",
        "en": "OpenBot has too much work in progress, try again later",
    },
    "agent_busy": {
        "zh-HK": SPEECH_AGENT_BUSY,
        "zh-TW": "OpenBot 現在很忙，請稍後再試",
        "en": "OpenBot is busy right now, please try again later",
    },
    "budget": {
        "zh-HK": SPEECH_BUDGET,
        "zh-TW": "OpenBot 這個連線的預算已用完，請檢查設定",
        "en": "This OpenBot connection's budget is used up, check the settings",
    },
    "unavailable": {
        "zh-HK": SPEECH_UNAVAILABLE,
        "zh-TW": "OpenBot 主機現在休眠中或已登出，請幾分鐘後再試",
        "en": "The OpenBot host is asleep or signed out, try again in a few minutes",
    },
    "provider_unavailable": {
        "zh-HK": SPEECH_PROVIDER_UNAVAILABLE,
        "zh-TW": "OpenBot agent 的 provider 無法使用，請檢查該 agent",
        "en": "The OpenBot agent's provider is unavailable, check that agent",
    },
    "empty_reply": {
        "zh-HK": SPEECH_EMPTY_REPLY,
        "zh-TW": "OpenBot 沒有提供回覆",
        "en": "OpenBot gave no reply",
    },
    "waiting_for_person": {
        "zh-HK": SPEECH_WAITING_FOR_PERSON,
        "zh-TW": "OpenBot 想問你一些事情，請到 OpenBot 對話繼續",
        "en": "OpenBot wants to ask you something, continue in the OpenBot chat",
    },
    "outcome_unknown": {
        "zh-HK": SPEECH_OUTCOME_UNKNOWN,
        "zh-TW": "OpenBot 未確認收到訊息，請到 OpenBot 檢查該 task",
        "en": "OpenBot did not confirm it received the message, check the task in OpenBot",
    },
    "task_failed": {
        "zh-HK": SPEECH_TASK_FAILED,
        "zh-TW": "OpenBot 任務未能完成",
        "en": "The OpenBot task could not finish",
    },
    "not_found": {
        "zh-HK": SPEECH_NOT_FOUND,
        "zh-TW": "OpenBot 找不到該 agent 或 task，請檢查設定",
        "en": "OpenBot could not find that agent or task, check the settings",
    },
    "access_denied": {
        "zh-HK": SPEECH_ACCESS_DENIED,
        "zh-TW": "OpenBot 沒有權限執行此動作，請檢查 MCP access 設定",
        "en": "OpenBot is not allowed to do that, check the MCP access settings",
    },
    "unknown_error": {
        "zh-HK": SPEECH_UNKNOWN_ERROR,
        "zh-TW": "OpenBot 暫時無法回覆，請稍後再試",
        "en": "OpenBot could not reply right now, try again later",
    },
    "timeout_announce": {
        "zh-HK": SPEECH_TIMEOUT_ANNOUNCE,
        "zh-TW": "OpenBot 尚未回答完，請到 OpenBot 對話查看",
        "en": "OpenBot has not finished yet, check the OpenBot chat",
    },
    "holding": {
        "zh-HK": "我睇下，完成後話你知。",
        "zh-TW": "我看一下，完成後告訴你。",
        "en": "Let me check, I will tell you when it is done.",
    },
}

# Messages that are failures, not task outcomes: the companion sensor goes
# straight back to idle instead of showing them as the last reply (E2).
_ERROR_KEYS: Final = frozenset(
    {
        "auth_error",
        "connection_error",
        "rate_limit",
        "busy",
        "agent_busy",
        "budget",
        "unavailable",
        "provider_unavailable",
        "outcome_unknown",
        "not_found",
        "access_denied",
        "unknown_error",
        "timeout_announce",
    }
)

_TOOL_ERROR_KINDS = {
    "provider_unavailable": "provider_unavailable",
    "rate_limited": "rate_limit",
    "concurrency_limited": "busy",
    "budget_limited": "budget",
    "outcome_unknown": "outcome_unknown",
    "waiting_for_person": "waiting_for_person",
    "not_found": "not_found",
    "access_denied": "access_denied",
}


def normalize_language(language: str | None) -> str:
    """Map an Assist language tag to one of the three supported reply languages."""
    tag = (language or "").strip().replace("_", "-").lower()
    if tag.startswith("en"):
        return "en"
    if tag.startswith("zh"):
        if any(part in tag for part in ("-hk", "-mo", "yue")):
            return "zh-HK"
        return "zh-TW"
    return DEFAULT_LANGUAGE


def speech_text(key: str, language: str | None = None) -> str:
    """Return the localised reply for a message key."""
    messages = _MESSAGES[key]
    return messages[normalize_language(language)]


def holding_phrase(language: str | None = None, configured: str | None = None) -> str:
    """Return the configured holding phrase, or the localised built-in one."""
    custom = (configured or "").strip()
    if custom:
        return custom
    return speech_text("holding", language)


def timeout_speech(language: str | None = None) -> str:
    """Return the localised timeout reply."""
    return speech_text("timeout_announce", language)


def speech_for_error(err: MCPError, language: str | None = None) -> str:
    """Return the spoken reply for a client error."""
    if isinstance(err, MCPAuthError):
        return speech_text("auth_error", language)
    if isinstance(err, MCPRateLimitError):
        return speech_text("rate_limit", language)
    if isinstance(err, MCPUnavailableError):
        return speech_text("unavailable", language)
    if isinstance(err, MCPEmptyReplyError):
        return speech_text("empty_reply", language)
    if isinstance(err, MCPConnectionError):
        return speech_text("connection_error", language)
    if isinstance(err, MCPToolError):
        kind = _TOOL_ERROR_KINDS.get(err.code)
        return speech_text(kind, language) if kind else speech_text("unknown_error", language)
    return speech_text("unknown_error", language)


def speech_for_result(result: dict[str, Any], language: str | None = None) -> str | None:
    """Return the spoken reply for a task result, or None while it is still running."""
    state = result.get("state")
    answer = result.get("answer")
    if state == STATE_COMPLETED:
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
        return speech_text("empty_reply", language)
    if state == STATE_WAITING_FOR_PERSON:
        return speech_text("waiting_for_person", language)
    if state in FAILED_STATES:
        return speech_text("task_failed", language)
    if state in RUNNING_STATES:
        return None
    return speech_text("empty_reply", language)


def is_error_speech(speech: str) -> bool:
    """True when a spoken reply is a failure rather than a task outcome."""
    return any(speech in _MESSAGES[key].values() for key in _ERROR_KEYS)
