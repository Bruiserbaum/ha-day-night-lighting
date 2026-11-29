"""Buttons: good night, good morning, cancel TV timer, setup check."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LightingConfigEntry
from .coordinator import LightingController
from .entity import LightingEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: LightingConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    async_add_entities(
        [
            ActionButton(c, "good_night", lambda: c.async_good_night("button")),
            ActionButton(c, "good_morning", lambda: c.async_good_morning("button")),
            ActionButton(c, "cancel_tv_timer", c.async_cancel_tv_timer),
            ActionButton(c, "run_setup_check", c.async_run_setup_check, EntityCategory.DIAGNOSTIC),
        ]
    )


class ActionButton(LightingEntity, ButtonEntity):
    def __init__(
        self,
        controller: LightingController,
        key: str,
        action: Callable[[], Awaitable[None]],
        category: EntityCategory | None = None,
    ) -> None:
        super().__init__(controller, key)
        self._action = action
        self._attr_entity_category = category

    async def async_press(self) -> None:
        await self._action()
