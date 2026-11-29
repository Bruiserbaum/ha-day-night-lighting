"""Numbers: night/day brightness and colour, TV timer length (changed live)."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightingConfigEntry
from .const import (
    CONF_DAY_BRIGHTNESS,
    CONF_DAY_KELVIN,
    CONF_NIGHT_BRIGHTNESS,
    CONF_NIGHT_KELVIN,
    CONF_TV_MINUTES,
    DEFAULTS,
)
from .coordinator import LightingController
from .entity import LightingEntity


@dataclass(frozen=True)
class Spec:
    key: str
    option: str
    lo: float
    hi: float
    step: float
    unit: str


SPECS = [
    Spec("night_brightness", CONF_NIGHT_BRIGHTNESS, 1, 100, 1, PERCENTAGE),
    Spec("night_warmth", CONF_NIGHT_KELVIN, 1800, 4000, 100, UnitOfTemperature.KELVIN),
    Spec("day_brightness", CONF_DAY_BRIGHTNESS, 1, 100, 1, PERCENTAGE),
    Spec("day_white", CONF_DAY_KELVIN, 2700, 6500, 100, UnitOfTemperature.KELVIN),
    Spec("tv_timer_minutes", CONF_TV_MINUTES, 5, 240, 5, UnitOfTime.MINUTES),
]


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(OptionNumber(entry.runtime_data, s) for s in SPECS)


class OptionNumber(LightingEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, controller: LightingController, spec: Spec) -> None:
        super().__init__(controller, spec.key)
        self.spec = spec
        self._attr_native_min_value = spec.lo
        self._attr_native_max_value = spec.hi
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit

    @property
    def native_value(self) -> float:
        try:
            return float(self.coordinator.opt(self.spec.option))
        except (TypeError, ValueError):
            return float(DEFAULTS[self.spec.option])

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.set_live_option(self.spec.option, int(value))
