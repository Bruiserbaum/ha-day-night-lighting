"""Binary sensor per zone: lights are on because of motion."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightingConfigEntry
from .coordinator import LightingController
from .entity import ZoneEntity, zone_subentries


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    for sub in zone_subentries(c):
        async_add_entities([MotionLightsOn(c, sub)], config_subentry_id=sub.subentry_id)


class MotionLightsOn(ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.LIGHT

    def __init__(self, controller: LightingController, subentry: ConfigSubentry) -> None:
        super().__init__(controller, subentry, "motion_lights_on")
        self._sensors = list(subentry.data.get("motion_sensors") or [])

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.motion.zone_lights(self.zone_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        zone = self.coordinator.zone(self.zone_id)
        return {
            "lights_on_from_motion": self.coordinator.motion.zone_lights(self.zone_id),
            "motion_sensors": self._sensors,
            "lights": zone.lights if zone else [],
            "off_after_minutes": zone.off_minutes if zone else None,
            "active_when": self.coordinator.config_entry.subentries[self.zone_id].data.get("active", "night"),
        }
