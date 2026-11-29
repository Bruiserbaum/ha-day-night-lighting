"""Day & Night Lighting: night/day looks, motion night-lights, voice good night/morning and a TV sleep timer."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .coordinator import LightingController

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type LightingConfigEntry = ConfigEntry[LightingController]


async def async_setup_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> bool:
    controller = LightingController(hass, entry)
    await controller.async_load_state()
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    async def _on_stop(_event: Event) -> None:
        await controller.async_shutdown_state()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop))
    await controller.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> bool:
    await entry.runtime_data.async_shutdown_state()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: LightingConfigEntry) -> None:
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()


async def _async_update_listener(hass: HomeAssistant, entry: LightingConfigEntry) -> None:
    if entry.runtime_data.consume_live_update():
        return
    await hass.config_entries.async_reload(entry.entry_id)
