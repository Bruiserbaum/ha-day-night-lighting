"""Switches: automatic control and motion lights (restored across restarts).

Both are configuration switches, so "turn off everything in the living room"
style area commands leave them alone, and turning one off is only a pause:
it comes back on at the next scheduled morning or night (see
LightingController.async_tick).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import LightingConfigEntry
from .coordinator import LightingController
from .entity import LightingEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities([FlagSwitch(c, "automatic_control", "enabled"), FlagSwitch(c, "motion_lights", "motion_enabled")])


class FlagSwitch(LightingEntity, SwitchEntity, RestoreEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, controller: LightingController, key: str, attr: str) -> None:
        super().__init__(controller, key)
        self._flag = attr

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            setattr(self.coordinator, self._flag, last.state != STATE_OFF)

    @property
    def is_on(self) -> bool:
        return bool(getattr(self.coordinator, self._flag))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_flag(self._flag, True, self._context)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_flag(self._flag, False, self._context)
