"""Constants for Day & Night Lighting."""

from __future__ import annotations

from typing import Any

DOMAIN = "day_night_lighting"
SUBENTRY_ZONE = "zone"

# Lights
CONF_STYLED = "styled_lights"
CONF_NEVER = "never_touch"
CONF_RESTYLE = "restyle_on_turn_on"
CONF_TRANSITION = "transition"

# Looks
CONF_NIGHT_BRIGHTNESS = "night_brightness"
CONF_NIGHT_KELVIN = "night_kelvin"
CONF_DAY_BRIGHTNESS = "day_brightness"
CONF_DAY_KELVIN = "day_kelvin"

# Night / morning
CONF_GOODNIGHT_OFF = "goodnight_off"
CONF_NIGHT_AT_TIME = "night_at_time"
CONF_NIGHT_TIME = "night_time"
CONF_MORNING_AT_TIME = "morning_at_time"
CONF_MORNING_TIME = "morning_time"
CONF_WEEKEND = "weekend_times"
CONF_WEEKEND_DAYS = "weekend_days"
CONF_WEEKEND_NIGHT_TIME = "weekend_night_time"
CONF_WEEKEND_MORNING_TIME = "weekend_morning_time"
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# Voice
CONF_VOICE = "voice_enabled"
CONF_NIGHT_PHRASES = "night_phrases"
CONF_MORNING_PHRASES = "morning_phrases"

# TV sleep timer
CONF_TVS = "tvs"
CONF_TV_MINUTES = "tv_minutes"
CONF_TV_ON_SCHEDULE = "tv_on_schedule"

# Zone subentry
CONF_SENSORS = "motion_sensors"
CONF_LIGHTS = "lights"
CONF_OFF_MINUTES = "off_minutes"
CONF_ACTIVE = "active"
ZONE_ACTIVE_OPTIONS = ["night", "day", "always"]
CONF_LUX_SENSOR = "illuminance_sensor"
CONF_LUX_LEVEL = "illuminance_level"
DEFAULT_LUX_LEVEL = 100  # lx: above this the room counts as bright enough

DEFAULTS: dict[str, Any] = {
    CONF_STYLED: [],
    CONF_NEVER: [],
    CONF_RESTYLE: True,
    CONF_TRANSITION: 2,
    CONF_NIGHT_BRIGHTNESS: 20,
    CONF_NIGHT_KELVIN: 2200,
    CONF_DAY_BRIGHTNESS: 100,
    CONF_DAY_KELVIN: 4000,
    CONF_GOODNIGHT_OFF: [],
    CONF_NIGHT_AT_TIME: False,
    CONF_NIGHT_TIME: "22:30:00",
    CONF_MORNING_AT_TIME: False,
    CONF_MORNING_TIME: "06:30:00",
    CONF_WEEKEND: False,
    CONF_WEEKEND_DAYS: ["sat", "sun"],
    CONF_WEEKEND_NIGHT_TIME: "23:30:00",
    CONF_WEEKEND_MORNING_TIME: "08:30:00",
    CONF_VOICE: True,
    CONF_NIGHT_PHRASES: ["good night", "goodnight", "night night"],
    CONF_MORNING_PHRASES: ["good morning"],
    CONF_TVS: [],
    CONF_TV_MINUTES: 60,
    CONF_TV_ON_SCHEDULE: False,
}

DEFAULT_OFF_MINUTES = 45

# Options the number entities change live, without a reload.
LIVE_OPTIONS = (
    CONF_NIGHT_BRIGHTNESS,
    CONF_NIGHT_KELVIN,
    CONF_DAY_BRIGHTNESS,
    CONF_DAY_KELVIN,
    CONF_TV_MINUTES,
)

COMMAND_TIMEOUT = 20  # seconds per service call
TICK_SECONDS = 30
STORAGE_VERSION = 1
