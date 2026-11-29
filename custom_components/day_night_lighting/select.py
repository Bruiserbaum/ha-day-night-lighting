"""Select: Day / Night mode."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightingConfigEntry
from .coordinator import LightingController
from .engine import Mode
from .entity import LightingEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([ModeSelect(entry.runtime_data)])


class ModeSelect(LightingEntity, SelectEntity):
    _attr_options = [Mode.DAY.value, Mode.NIGHT.value]

    def __init__(self, controller: LightingController) -> None:
        super().__init__(controller, "mode")

    @property
    def current_option(self) -> str:
        return self.coordinator.mode.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {
            "changed_by": c.mode_source,
            "changed_at": c.mode_changed.isoformat() if c.mode_changed else None,
            "activity": list(c.activity),
        }

    async def async_select_option(self, option: str) -> None:
        # A plain mode switch: restyles lights, but no TV timer or good-night turn-offs.
        await self.coordinator.async_set_mode(Mode(option), "manual", tv_timer=False, extras=False)
