"""Tests for the persistent conversation session store."""

from __future__ import annotations

from custom_components.openbot_conversation.session import SessionStore


def _clock(start: float = 1000.0):
    state = {"now": start}
    return state, lambda: state["now"]


async def test_set_get_and_flush_roundtrip(hass) -> None:
    """Sessions persist across a new store instance (HA restart)."""
    clock, now = _clock()
    store = SessionStore(hass, now=now, save_delay=0)
    await store.async_load()
    store.async_set("conv-1", "task-1", "rcpt-1", entry_id="entry-1", now=now())
    record = store.get("conv-1")
    assert record is not None
    assert record.task_ref == "task-1"
    assert record.receipt == "rcpt-1"
    assert record.updated_at == 1000.0
    assert record.entry_id == "entry-1"
    await store.async_flush()

    reloaded = SessionStore(hass, now=now, save_delay=0)
    await reloaded.async_load()
    record = reloaded.get("conv-1")
    assert record is not None
    assert record.task_ref == "task-1"
    assert record.receipt == "rcpt-1"


async def test_ttl_300_seconds(hass) -> None:
    """A session older than 300 seconds is expired and returns None."""
    clock, now = _clock()
    store = SessionStore(hass, now=now, save_delay=0)
    await store.async_load()
    store.async_set("conv-1", "task-1", "rcpt-1", entry_id="entry-1", now=1000.0)

    clock["now"] = 1300.0
    assert store.get("conv-1") is not None  # exactly 300s is still valid

    clock["now"] = 1300.01
    assert store.get("conv-1") is None

    clock["now"] = 1000.0
    store.async_set("conv-2", "task-2", "rcpt-2", entry_id="entry-1", now=1000.0)
    clock["now"] = 1400.0
    # Expired records are purged from the saved payload too.
    assert store._data()["sessions"] == {}


async def test_touch_updates_receipt_and_timestamp(hass) -> None:
    """Each answer refreshes updated_at and stores the newest receipt."""
    clock, now = _clock()
    store = SessionStore(hass, now=now, save_delay=0)
    await store.async_load()
    store.async_set("conv-1", "task-1", "rcpt-1", entry_id="entry-1")
    clock["now"] = 1200.0
    store.async_set("conv-1", "task-1", "rcpt-2", entry_id="entry-1")
    record = store.get("conv-1")
    assert record is not None
    assert record.receipt == "rcpt-2"
    assert record.updated_at == 1200.0

    clock["now"] = 1400.0
    assert store.get("conv-1") is not None  # 200s since last touch


async def test_remove_and_sessions_for_entry(hass) -> None:
    """Sessions are filtered per entry and can be removed."""
    clock, now = _clock()
    store = SessionStore(hass, now=now, save_delay=0)
    await store.async_load()
    store.async_set("conv-1", "task-1", "rcpt-1", entry_id="entry-1")
    store.async_set("conv-2", "task-2", "rcpt-2", entry_id="entry-2")
    store.async_set("conv-3", "task-3", "rcpt-3", entry_id="entry-1")

    entry1 = dict(store.sessions_for_entry("entry-1"))
    assert set(entry1) == {"conv-1", "conv-3"}
    assert entry1["conv-1"].task_ref == "task-1"

    store.async_remove("conv-1")
    assert store.get("conv-1") is None
    assert set(dict(store.sessions_for_entry("entry-1"))) == {"conv-3"}


async def test_expired_records_not_returned_for_entry(hass) -> None:
    """sessions_for_entry skips expired sessions."""
    clock, now = _clock()
    store = SessionStore(hass, now=now, save_delay=0)
    await store.async_load()
    store.async_set("conv-1", "task-1", "rcpt-1", entry_id="entry-1", now=1000.0)
    clock["now"] = 1301.0
    assert store.sessions_for_entry("entry-1") == []


async def test_corrupt_storage_is_tolerated(hass) -> None:
    """Malformed saved data is ignored instead of crashing setup."""
    store = SessionStore(hass, now=lambda: 1000.0, save_delay=0)
    await store._store.async_save(
        {
            "sessions": {
                "bad-1": "not-a-dict",
                "bad-2": {"task_ref": 5},
                "good": {
                    "task_ref": "task-1",
                    "receipt": "rcpt-1",
                    "updated_at": 1000.0,
                },
            }
        }
    )
    await store.async_load()
    assert store.get("bad-1") is None
    assert store.get("bad-2") is None
    assert store.get("good").task_ref == "task-1"  # type: ignore[union-attr]
