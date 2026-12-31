"""Constants for the OpenBot Conversation integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "openbot_conversation"
NAME: Final = "OpenBot Conversation"

# Config entry fields
CONF_NAME: Final = "name"
CONF_MCP_URL: Final = "mcp_url"
CONF_API_KEY: Final = "api_key"
CONF_AGENT_ID: Final = "agent_id"
CONF_GRACE_PERIOD: Final = "grace_period"
CONF_HOLDING_PHRASE: Final = "holding_phrase"
CONF_FALLBACK_SATELLITE: Final = "fallback_satellite"

DEFAULT_GRACE_PERIOD: Final = 10
MIN_GRACE_PERIOD: Final = 3
MAX_GRACE_PERIOD: Final = 60
DEFAULT_HOLDING_PHRASE: Final = "我睇下，完成後話你知。"
DEFAULT_LANGUAGE: Final = "zh-HK"

# Session storage (.storage key + version, PLAN section 10)
STORAGE_KEY: Final = "openbot_conversation"
STORAGE_VERSION: Final = 1
SESSION_TTL: Final = 300
STORAGE_SAVE_DELAY: Final = 5

# MCP Streamable HTTP. Header names live here only (PLAN section 9).
MCP_PROTOCOL_VERSION: Final = "2025-11-25"
MCP_CLIENT_NAME: Final = "openbot-conversation"
MCP_CLIENT_VERSION: Final = "0.4.0"
MCP_ACCEPT: Final = "application/json, text/event-stream"
HEADER_SESSION_ID: Final = "Mcp-Session-Id"
HEADER_PROTOCOL_VERSION: Final = "MCP-Protocol-Version"
HEADER_AUTHORIZATION: Final = "Authorization"

# HTTP / task limits
HTTP_TIMEOUT: Final = 45
WAIT_FOR_TASK_SECONDS: Final = 25
POLL_INTERVAL: Final = 5
POLL_BUDGET_SECONDS: Final = 3600
# Inline polling when no assist_satellite can announce (Amendment A).
NO_SATELLITE_BUDGET_SECONDS: Final = 300

# Background announce (Phase 3)
ASSIST_SATELLITE_DOMAIN: Final = "assist_satellite"
SERVICE_ANNOUNCE: Final = "announce"

# MCP tools
TOOL_LIST_AGENTS: Final = "list_agents"
TOOL_START_TASK: Final = "start_task"
TOOL_SEND_TASK_MESSAGE: Final = "send_task_message"
TOOL_GET_TASK_RESULT: Final = "get_task_result"
TOOL_WAIT_FOR_TASK: Final = "wait_for_task"
TOOL_CLOSE_TASK: Final = "close_task"

# Task states reported by OpenBot
RUNNING_STATES: Final = frozenset({"queued", "starting", "running"})
STATE_WAITING_FOR_PERSON: Final = "waiting_for_person"
STATE_COMPLETED: Final = "completed"
FAILED_STATES: Final = frozenset({"interrupted", "cancelled", "failed"})

# close_task service
SERVICE_CLOSE_TASK: Final = "close_task"
ATTR_ENTRY_ID: Final = "entry_id"

# broadcast service (PLAN section 25, E5)
SERVICE_BROADCAST: Final = "broadcast"
ATTR_MESSAGE: Final = "message"
ATTR_SATELLITE_ID: Final = "satellite_id"

# Companion status sensor (PLAN section 24, E2)
STATUS_IDLE: Final = "idle"
STATUS_WAITING: Final = "waiting"
STATUS_DONE: Final = "done"
SENSOR_DONE_RESET_SECONDS: Final = 10

# Error speech (PLAN section 12)
SPEECH_AUTH_ERROR: Final = "OpenBot 連線唔到，請檢查設定"
SPEECH_CONNECTION_ERROR: Final = "OpenBot 連線唔到，請檢查設定"
SPEECH_RATE_LIMIT: Final = "已達 OpenBot 每小時 30 條訊息上限，請稍後再試"
SPEECH_BUSY: Final = "OpenBot 而家太多工作進行緊，請遲啲再試"
SPEECH_BUDGET: Final = "OpenBot 呢個連線嘅預算用完咗，請檢查設定"
SPEECH_UNAVAILABLE: Final = "OpenBot 主機而家休眠緊或者登出咗，請幾分鐘後再試"
SPEECH_PROVIDER_UNAVAILABLE: Final = "OpenBot agent 嘅 provider 開唔到，請檢查該 agent"
SPEECH_EMPTY_REPLY: Final = "OpenBot 冇畀到回覆"
SPEECH_WAITING_FOR_PERSON: Final = "OpenBot 想問你嘢，請去 OpenBot 對話入面繼續"
SPEECH_OUTCOME_UNKNOWN: Final = "OpenBot 未確認收到訊息，請去 OpenBot 檢查個 task 先"
SPEECH_TASK_FAILED: Final = "OpenBot 個任務未能完成"
SPEECH_NOT_FOUND: Final = "OpenBot 搵唔到個 agent 或者 task，請檢查設定"
SPEECH_ACCESS_DENIED: Final = "OpenBot 冇權限做呢個動作，請檢查 MCP access 設定"
SPEECH_UNKNOWN_ERROR: Final = "OpenBot 暫時未能回覆，請稍後再試"
SPEECH_TIMEOUT_ANNOUNCE: Final = "OpenBot 仲未答完，請去 OpenBot 對話入面睇下"
SPEECH_NO_SATELLITE_TIMEOUT: Final = SPEECH_TIMEOUT_ANNOUNCE
# Agent reports busy=true in list_agents (PLAN section 24, E10).
SPEECH_AGENT_BUSY: Final = "OpenBot 而家忙緊，請遲啲再試"
