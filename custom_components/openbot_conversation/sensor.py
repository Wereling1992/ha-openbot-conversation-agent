"""Companion status sensor for the OpenBot Conversation entry (PLAN section 24, E2)."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from . import OpenBotRuntime
from .const import (
    DOMAIN,
    SENSOR_DONE_RESET_SECONDS,
    STATUS_DONE,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the single status sensor for a config entry."""
    runtime: OpenBotRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([OpenBotStatusSensor(entry, runtime)])


class OpenBotStatusSensor(SensorEntity):
    """Shows idle / waiting / done and the last reply text."""

    _attr_should_poll = False
    _attr_icon = "mdi:robot-outline"

    def __init__(self, entry: ConfigEntry, runtime: OpenBotRuntime) -> None:
        """Initialise the sensor from the entry's shared status object."""
        self._entry = entry
        self._runtime = runtime
        self._status = runtime.status
        self._attr_name = f"{DOMAIN}_{entry.title}_status"
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._reset_unsub: CALLBACK_TYPE | None = None

    @property
    def native_value(self) -> str:
        """Return idle, waiting or done."""
        return self._status.state

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the last reply text for Lovelace cards."""
        return {"last_reply": self._status.last_reply}

    async def async_added_to_hass(self) -> None:
        """Subscribe to status changes."""
        self._status.add_listener(self._handle_status)

    async def async_will_remove_from_hass(self) -> None:
        """Unsubscribe and cancel a pending done -> idle reset."""
        self._status.remove_listener(self._handle_status)
        self._cancel_reset()

    @callback
    def _cancel_reset(self) -> None:
        if self._reset_unsub is not None:
            self._reset_unsub()
            self._reset_unsub = None

    @callback
    def _handle_status(self) -> None:
        self._cancel_reset()
        if self._status.state == STATUS_DONE:
            self._reset_unsub = async_call_later(
                self.hass, SENSOR_DONE_RESET_SECONDS, self._async_reset_done
            )
        self.async_write_ha_state()

    @callback
    def _async_reset_done(self, _now: datetime) -> None:
        self._reset_unsub = None
        self._runtime.status.set_idle()
