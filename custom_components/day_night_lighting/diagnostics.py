"""Diagnostics download."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import LightingConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: LightingConfigEntry) -> dict[str, Any]:
    c = entry.runtime_data
    level, report = c.setup_report()
    return {
        "options": dict(entry.options),
        "zones": {s.title: dict(s.data) for s in entry.subentries.values()},
        "state": c.snapshot(),
        "setup_check": {"level": level, "report": report},
    }
