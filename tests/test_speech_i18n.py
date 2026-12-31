"""Tests for language-aware speech replies (PLAN section 24, E4)."""

from __future__ import annotations

import pytest
from test_announce import announce_calls  # noqa: F401  (pytest fixture)
from test_conversation import make_client, patched_client  # noqa: F401
from test_deferred import RUNNING, entity_for, say, setup_entry, wait_for

from custom_components.openbot_conversation import announce as announce_mod
from custom_components.openbot_conversation import conversation as conversation_mod
from custom_components.openbot_conversation.announce import DeferredPoll
from custom_components.openbot_conversation.client import (
    MCPAuthError,
    MCPConnectionError,
    MCPToolError,
)
from custom_components.openbot_conversation.const import (
    CONF_HOLDING_PHRASE,
    DEFAULT_HOLDING_PHRASE,
    SPEECH_AUTH_ERROR,
    SPEECH_BUSY,
    SPEECH_NOT_FOUND,
    SPEECH_TIMEOUT_ANNOUNCE,
    SPEECH_WAITING_FOR_PERSON,
)
from custom_components.openbot_conversation.speech import (
    _MESSAGES,
    SUPPORTED_LANGUAGES,
    holding_phrase,
    normalize_language,
    speech_for_error,
    speech_for_result,
    speech_text,
    timeout_speech,
)


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("en", "en"),
        ("en-US", "en"),
        ("en-GB", "en"),
        ("zh-HK", "zh-HK"),
        ("zh-Hant-HK", "zh-HK"),
        ("zh-yue", "zh-HK"),
        ("zh-MO", "zh-HK"),
        ("zh-TW", "zh-TW"),
        ("zh-Hant", "zh-TW"),
        ("zh-CN", "zh-TW"),
        ("zh-Hans-CN", "zh-TW"),
        (None, "zh-HK"),
        ("", "zh-HK"),
        ("fr-FR", "zh-HK"),
    ],
)
def test_normalize_language(tag, expected) -> None:
    """Language tags map onto the three supported reply languages."""
    assert normalize_language(tag) == expected


def test_catalog_has_three_languages_for_every_key() -> None:
    """Every spoken message exists in zh-HK, zh-TW and en."""
    assert SUPPORTED_LANGUAGES == ("zh-HK", "zh-TW", "en")
    for key, messages in _MESSAGES.items():
        assert set(messages) == set(SUPPORTED_LANGUAGES), key
        assert all(messages[lang].strip() for lang in SUPPORTED_LANGUAGES), key


def test_default_language_keeps_existing_constants() -> None:
    """zh-HK defaults are byte-identical to the old constants."""
    assert speech_for_error(MCPAuthError("401")) == SPEECH_AUTH_ERROR
    assert speech_for_error(MCPToolError("not_found")) == SPEECH_NOT_FOUND
    assert speech_for_error(MCPToolError("concurrency_limited")) == SPEECH_BUSY
    assert speech_for_result({"state": "waiting_for_person"}) == SPEECH_WAITING_FOR_PERSON
    assert timeout_speech() == SPEECH_TIMEOUT_ANNOUNCE
    assert holding_phrase() == DEFAULT_HOLDING_PHRASE


def test_error_speeches_are_localised() -> None:
    """The same error is spoken in English or Traditional Chinese on request."""
    assert speech_for_error(MCPAuthError("401"), "en") == (
        "OpenBot could not be reached, check the settings"
    )
    assert speech_for_error(MCPAuthError("401"), "zh-TW") == "OpenBot 連線不到，請檢查設定"
    assert speech_for_error(MCPConnectionError("x"), "en-US").startswith("OpenBot could not")
    assert speech_for_error(MCPToolError("rate_limited"), "en").startswith("Reached OpenBot")
    assert speech_for_error(MCPToolError("provider_unavailable"), "zh-TW").endswith(
        "請檢查該 agent"
    )
    assert speech_for_error(MCPToolError("something_new"), "en") == (
        "OpenBot could not reply right now, try again later"
    )


def test_result_speeches_are_localised() -> None:
    """Task outcome speeches follow the language; answers stay verbatim."""
    assert speech_for_result({"state": "completed", "answer": "Hello"}, "en") == "Hello"
    assert speech_for_result({"state": "completed", "answer": ""}, "en") == (
        "OpenBot gave no reply"
    )
    assert speech_for_result({"state": "waiting_for_person"}, "en") == (
        "OpenBot wants to ask you something, continue in the OpenBot chat"
    )
    assert speech_for_result({"state": "failed"}, "zh-TW") == "OpenBot 任務未能完成"
    assert speech_for_result({"state": "running"}, "en") is None


def test_holding_phrase_custom_wins_over_language() -> None:
    """A configured holding phrase is used as-is in every language."""
    assert holding_phrase("en", "One moment") == "One moment"
    assert holding_phrase("en", "") == "Let me check, I will tell you when it is done."
    assert holding_phrase("zh-TW", None) == "我看一下，完成後告訴你。"
    assert speech_text("holding", "zh-HK") == DEFAULT_HOLDING_PHRASE


async def test_deferred_holding_phrase_uses_request_language(
    hass, patched_client, announce_calls, monkeypatch
) -> None:
    """E4: a slow English request gets the English holding phrase and announce."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(wait=RUNNING, result={"state": "completed", "answer": "答案"})
    await setup_entry(
        hass, patched_client, client, grace=0.02, options={CONF_HOLDING_PHRASE: ""}
    )
    entity = entity_for(hass)

    speech, result = await say(
        entity, hass, satellite_id="assist_satellite.kitchen", language="en-US"
    )

    assert speech == "Let me check, I will tell you when it is done."
    assert result.response.language == "en-US"
    await wait_for(lambda: announce_calls)
    assert announce_calls == [{"entity_id": "assist_satellite.kitchen", "message": "答案"}]


async def test_auth_error_uses_request_language(hass, patched_client) -> None:
    """E4: an auth failure on an English request is spoken in English."""
    client = make_client(start=MCPAuthError("401"))
    await setup_entry(hass, patched_client, client)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, language="en")

    assert speech == "OpenBot could not be reached, check the settings"


async def test_inline_timeout_uses_request_language(hass, patched_client, monkeypatch) -> None:
    """E4: no-satellite inline timeout is spoken in the request language."""
    monkeypatch.setattr(conversation_mod, "POLL_INTERVAL", 0.01)
    monkeypatch.setattr(conversation_mod, "NO_SATELLITE_BUDGET_SECONDS", 0.03)
    client = make_client(wait=RUNNING, result=RUNNING)
    await setup_entry(hass, patched_client, client, grace=0.02)
    entity = entity_for(hass)

    speech, _ = await say(entity, hass, language="en")

    assert speech == "OpenBot has not finished yet, check the OpenBot chat"
    assert speech != SPEECH_TIMEOUT_ANNOUNCE


async def test_deferred_timeout_announces_in_request_language(
    hass, announce_calls, monkeypatch
) -> None:
    """E4: DeferredPoll's timeout line uses the language captured at request time."""
    monkeypatch.setattr(announce_mod, "POLL_INTERVAL", 0.01)
    client = make_client(result=RUNNING)
    job = DeferredPoll(
        hass,
        client,
        "rcpt-1",
        "assist_satellite.kitchen",
        language="en",
        budget=0.03,
    )

    await job.async_run()

    assert announce_calls == [
        {
            "entity_id": "assist_satellite.kitchen",
            "message": "OpenBot has not finished yet, check the OpenBot chat",
        }
    ]


async def test_deferred_auth_error_announces_in_request_language(
    hass, announce_calls
) -> None:
    """E4: DeferredPoll localises auth failures too."""
    client = make_client(result=MCPAuthError("401"))
    job = DeferredPoll(
        hass, client, "rcpt-1", "assist_satellite.kitchen", language="zh-TW", budget=1
    )

    await job.async_run()

    assert announce_calls[0]["message"] == "OpenBot 連線不到，請檢查設定"
