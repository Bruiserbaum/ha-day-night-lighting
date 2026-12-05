"""Config, options and motion-zone flows for Day & Night Lighting."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import (
    CONF_ACTIVE,
    ZONE_ACTIVE_OPTIONS,
    CONF_DAY_BRIGHTNESS,
    CONF_DAY_KELVIN,
    CONF_GOODNIGHT_OFF,
    CONF_LIGHTS,
    CONF_LUX_LEVEL,
    CONF_LUX_SENSOR,
    CONF_MORNING_AT_TIME,
    CONF_MORNING_PHRASES,
    CONF_MORNING_TIME,
    CONF_NEVER,
    CONF_NIGHT_AT_TIME,
    CONF_NIGHT_BRIGHTNESS,
    CONF_NIGHT_KELVIN,
    CONF_NIGHT_PHRASES,
    CONF_NIGHT_TIME,
    CONF_OFF_MINUTES,
    CONF_RESTYLE,
    CONF_SENSORS,
    CONF_STYLED,
    CONF_TRANSITION,
    CONF_TV_MINUTES,
    CONF_TV_ON_SCHEDULE,
    CONF_TVS,
    CONF_VOICE,
    CONF_WEEKEND,
    CONF_WEEKEND_DAYS,
    CONF_WEEKEND_MORNING_TIME,
    CONF_WEEKEND_NIGHT_TIME,
    DEFAULT_LUX_LEVEL,
    DEFAULT_OFF_MINUTES,
    DEFAULTS,
    DOMAIN,
    SUBENTRY_ZONE,
    WEEKDAYS,
)
from .coordinator import clean_phrases

_BOOL = sel.BooleanSelector()
_TIME = sel.TimeSelector()
_LIGHTS = sel.EntitySelector(sel.EntitySelectorConfig(domain="light", multiple=True))
_PHRASES = sel.TextSelector(sel.TextSelectorConfig(multiple=True))


def _num(lo: float, hi: float, step: float, unit: str) -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(min=lo, max=hi, step=step, unit_of_measurement=unit, mode=sel.NumberSelectorMode.BOX)
    )


def _slider(lo: float, hi: float, step: float, unit: str) -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(min=lo, max=hi, step=step, unit_of_measurement=unit, mode=sel.NumberSelectorMode.SLIDER)
    )


LIGHTS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_STYLED): _LIGHTS,
        vol.Optional(CONF_NEVER): _LIGHTS,
        vol.Required(CONF_RESTYLE): _BOOL,
        vol.Required(CONF_TRANSITION): _num(0, 30, 1, "s"),
    }
)

LOOKS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NIGHT_BRIGHTNESS): _slider(1, 100, 1, "%"),
        vol.Required(CONF_NIGHT_KELVIN): _slider(1800, 4000, 100, "K"),
        vol.Required(CONF_DAY_BRIGHTNESS): _slider(1, 100, 1, "%"),
        vol.Required(CONF_DAY_KELVIN): _slider(2700, 6500, 100, "K"),
    }
)

SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NIGHT_AT_TIME): _BOOL,
        vol.Required(CONF_NIGHT_TIME): _TIME,
        vol.Required(CONF_MORNING_AT_TIME): _BOOL,
        vol.Required(CONF_MORNING_TIME): _TIME,
        vol.Required(CONF_WEEKEND, default=DEFAULTS[CONF_WEEKEND]): _BOOL,
        vol.Optional(CONF_WEEKEND_DAYS): sel.SelectSelector(
            sel.SelectSelectorConfig(options=WEEKDAYS, multiple=True, translation_key="weekday")
        ),
        vol.Required(CONF_WEEKEND_NIGHT_TIME, default=DEFAULTS[CONF_WEEKEND_NIGHT_TIME]): _TIME,
        vol.Required(CONF_WEEKEND_MORNING_TIME, default=DEFAULTS[CONF_WEEKEND_MORNING_TIME]): _TIME,
        vol.Optional(CONF_GOODNIGHT_OFF): _LIGHTS,
    }
)

VOICE_TV_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_VOICE): _BOOL,
        vol.Optional(CONF_NIGHT_PHRASES): _PHRASES,
        vol.Optional(CONF_MORNING_PHRASES): _PHRASES,
        vol.Optional(CONF_TVS): sel.EntitySelector(
            sel.EntitySelectorConfig(domain=["media_player", "remote", "switch"], multiple=True)
        ),
        vol.Required(CONF_TV_MINUTES): _num(5, 240, 5, "min"),
        vol.Required(CONF_TV_ON_SCHEDULE): _BOOL,
    }
)

# Multi-selects that should be stored as [] when cleared in the form.
LIST_KEYS = {
    "lights": (CONF_STYLED, CONF_NEVER),
    "schedule": (CONF_GOODNIGHT_OFF, CONF_WEEKEND_DAYS),
    "voice_tv": (CONF_NIGHT_PHRASES, CONF_MORNING_PHRASES, CONF_TVS),
}
SCHEMAS = {"lights": LIGHTS_SCHEMA, "looks": LOOKS_SCHEMA, "schedule": SCHEDULE_SCHEMA, "voice_tv": VOICE_TV_SCHEMA}


def _normalize(step: str, user_input: dict[str, Any]) -> dict[str, Any]:
    data = dict(user_input)
    for key in LIST_KEYS.get(step, ()):
        data[key] = list(data.get(key) or [])
    for key in (CONF_NIGHT_BRIGHTNESS, CONF_NIGHT_KELVIN, CONF_DAY_BRIGHTNESS, CONF_DAY_KELVIN, CONF_TV_MINUTES, CONF_TRANSITION):
        if key in data:
            data[key] = int(data[key])
    if step == "voice_tv":
        data[CONF_NIGHT_PHRASES] = clean_phrases(data[CONF_NIGHT_PHRASES])
        data[CONF_MORNING_PHRASES] = clean_phrases(data[CONF_MORNING_PHRASES])
    return data


def _validate(step: str, data: dict[str, Any]) -> dict[str, str]:
    if step == "schedule":
        if data[CONF_NIGHT_AT_TIME] and data[CONF_MORNING_AT_TIME] and data[CONF_NIGHT_TIME] == data[CONF_MORNING_TIME]:
            return {"base": "same_time"}
        if data[CONF_WEEKEND]:
            if not data[CONF_WEEKEND_DAYS]:
                return {"base": "no_days_off"}
            if (
                data[CONF_NIGHT_AT_TIME]
                and data[CONF_MORNING_AT_TIME]
                and data[CONF_WEEKEND_NIGHT_TIME] == data[CONF_WEEKEND_MORNING_TIME]
            ):
                return {"base": "same_time"}
    if step == "voice_tv":
        if set(data[CONF_NIGHT_PHRASES]) & set(data[CONF_MORNING_PHRASES]):
            return {"base": "phrase_clash"}
        if data[CONF_VOICE] and (not data[CONF_NIGHT_PHRASES] or not data[CONF_MORNING_PHRASES]):
            return {"base": "no_phrases"}
    if step == "looks" and data[CONF_NIGHT_BRIGHTNESS] > data[CONF_DAY_BRIGHTNESS]:
        return {"base": "night_brighter"}
    return {}


class DayNightLightingConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._title = "Day & Night Lighting"
        self._options: dict[str, Any] = dict(DEFAULTS)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DayNightLightingOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneSubentryFlow}

    async def _step(self, step: str, nxt: str | None, user_input: dict[str, Any] | None, extra: vol.Schema | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if extra is not None and CONF_NAME in user_input:
                self._title = user_input.pop(CONF_NAME)
            data = _normalize(step, user_input)
            errors = _validate(step, data)
            if not errors:
                self._options.update(data)
                if nxt is None:
                    return self.async_create_entry(title=self._title, data={}, options=self._options)
                return await getattr(self, f"async_step_{nxt}")()
        schema = SCHEMAS[step] if extra is None else extra.extend(SCHEMAS[step].schema)
        values = {**self._options, CONF_NAME: self._title, **(user_input or {})}
        return self.async_show_form(
            step_id="user" if extra is not None else step,
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
            last_step=nxt is None,
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        name = vol.Schema({vol.Required(CONF_NAME): sel.TextSelector()})
        return await self._step("lights", "looks", user_input, extra=name)

    async def async_step_looks(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._step("looks", "schedule", user_input)

    async def async_step_schedule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._step("schedule", "voice_tv", user_input)

    async def async_step_voice_tv(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._step("voice_tv", None, user_input)


class DayNightLightingOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["lights", "looks", "schedule", "voice_tv"])

    async def _edit(self, step: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        current = {**DEFAULTS, **self.config_entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _normalize(step, user_input)
            errors = _validate(step, data)
            if not errors:
                return self.async_create_entry(data={**current, **data})
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(SCHEMAS[step], {**current, **(user_input or {})}),
            errors=errors,
        )

    async def async_step_lights(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._edit("lights", user_input)

    async def async_step_looks(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._edit("looks", user_input)

    async def async_step_schedule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._edit("schedule", user_input)

    async def async_step_voice_tv(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._edit("voice_tv", user_input)


class ZoneSubentryFlow(ConfigSubentryFlow):
    """A motion zone: these sensors turn on these lights at night."""

    @staticmethod
    def _schema() -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_NAME): sel.TextSelector(),
                vol.Required(CONF_SENSORS): sel.EntitySelector(
                    sel.EntitySelectorConfig(
                        domain="binary_sensor",
                        device_class=[
                            BinarySensorDeviceClass.MOTION,
                            BinarySensorDeviceClass.OCCUPANCY,
                            BinarySensorDeviceClass.PRESENCE,
                        ],
                        multiple=True,
                    )
                ),
                vol.Required(CONF_LIGHTS): _LIGHTS,
                vol.Required(CONF_ACTIVE, default="night"): sel.SelectSelector(
                    sel.SelectSelectorConfig(options=ZONE_ACTIVE_OPTIONS, translation_key="zone_active",
                                             mode=sel.SelectSelectorMode.LIST)
                ),
                vol.Required(CONF_OFF_MINUTES, default=DEFAULT_OFF_MINUTES): _num(1, 240, 1, "min"),
                vol.Optional(CONF_LUX_SENSOR): sel.EntitySelector(
                    sel.EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.ILLUMINANCE)
                ),
                vol.Required(CONF_LUX_LEVEL, default=DEFAULT_LUX_LEVEL): _num(0, 100000, 1, "lx"),
            }
        )

    def _validate(self, data: dict[str, Any]) -> dict[str, str]:
        if not data.get(CONF_SENSORS):
            return {CONF_SENSORS: "required"}
        if not data.get(CONF_LIGHTS):
            return {CONF_LIGHTS: "required"}
        never = set(self._get_entry().options.get(CONF_NEVER) or [])
        if set(data[CONF_LIGHTS]) <= never:
            return {CONF_LIGHTS: "all_never_touch"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input)
            if not errors:
                data = {k: v for k, v in user_input.items() if k != CONF_NAME}
                return self.async_create_entry(title=user_input[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(self._schema(), user_input or {}), errors=errors
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input)
            if not errors:
                data = {k: v for k, v in user_input.items() if k != CONF_NAME}
                return self.async_update_and_abort(self._get_entry(), subentry, title=user_input[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._schema(), user_input or {**subentry.data, CONF_NAME: subentry.title}
            ),
            errors=errors,
        )
