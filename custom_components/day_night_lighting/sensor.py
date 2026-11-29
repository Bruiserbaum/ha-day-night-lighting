"""Sensors: TV sleep timer, setup check, per-zone 'lights off at'."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightingConfigEntry
from .coordinator import LightingController
from .entity import LightingEntity, ZoneEntity, zone_subentries


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities([TvTimerSensor(c), SetupCheckSensor(c)])
    for sub in zone_subentries(c):
        async_add_entities([ZoneOffAtSensor(c, sub)], config_subentry_id=sub.subentry_id)


class TvTimerSensor(LightingEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, controller: LightingController) -> None:
        super().__init__(controller, "tv_sleep_timer")

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.tv_deadline


class SetupCheckSensor(LightingEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "warning", "problem"]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller: LightingController) -> None:
        super().__init__(controller, "setup_check")

    @property
    def native_value(self) -> str:
        return self.coordinator.setup_report()[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"report": self.coordinator.setup_report()[1]}


class ZoneOffAtSensor(ZoneEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, controller: LightingController, subentry: ConfigSubentry) -> None:
        super().__init__(controller, subentry, "lights_off_at")

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.motion.deadline.get(self.zone_id)
