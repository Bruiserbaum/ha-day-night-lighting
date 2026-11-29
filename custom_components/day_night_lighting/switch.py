"""Switches: automatic control and night motion lights (restored across restarts)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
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
        setattr(self.coordinator, self._flag, True)
        self.coordinator.async_update_listeners()

    async def async_turn_off(self, **kwargs: Any) -> None:
        setattr(self.coordinator, self._flag, False)
        self.coordinator.async_update_listeners()
