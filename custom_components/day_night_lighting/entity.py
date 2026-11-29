"""Base entities for Day & Night Lighting."""

from __future__ import annotations

from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LightingController


class LightingEntity(CoordinatorEntity[LightingController]):
    """Entity on the main device."""

    _attr_has_entity_name = True

    def __init__(self, controller: LightingController, key: str) -> None:
        super().__init__(controller)
        entry = controller.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="BaumHome",
            model="Day & Night Lighting",
        )


class ZoneEntity(CoordinatorEntity[LightingController]):
    """Entity on a motion zone's own device."""

    _attr_has_entity_name = True

    def __init__(self, controller: LightingController, subentry: ConfigSubentry, key: str) -> None:
        super().__init__(controller)
        entry = controller.config_entry
        self.zone_id = subentry.subentry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{subentry.subentry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{subentry.subentry_id}")},
            name=f"{subentry.title} motion lights",
            manufacturer="BaumHome",
            model="Day & Night Lighting zone",
        )


def zone_subentries(controller: LightingController) -> list[ConfigSubentry]:
    from .const import SUBENTRY_ZONE  # noqa: PLC0415

    return [s for s in controller.config_entry.subentries.values() if s.subentry_type == SUBENTRY_ZONE]
