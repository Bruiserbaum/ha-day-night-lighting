"""Pure decision logic for Day & Night Lighting (no Home Assistant imports).

Everything here is deterministic and unit tested; the controller feeds it
states and times and carries out what it returns.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any


class Mode(StrEnum):
    DAY = "day"
    NIGHT = "night"


# Zone setting "active": when motion turns the zone's lights on.
ZONE_ACTIVE = {
    "night": frozenset({Mode.NIGHT}),
    "day": frozenset({Mode.DAY}),  # e.g. a bedroom: never switched on while people sleep
    "always": frozenset({Mode.DAY, Mode.NIGHT}),
}


@dataclass(frozen=True)
class Look:
    """How lights should look in a mode."""

    brightness_pct: int
    kelvin: int


# Color modes that can show a colour (and so can fake a white temperature).
COLOR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def light_capability(modes: Iterable[str] | None) -> str:
    """'white' (tunable white), 'color', 'dim' or 'onoff'."""
    modes = set(modes or ())
    if "color_temp" in modes:
        return "white"
    if modes & COLOR_MODES:
        return "color"
    if modes - {"onoff"}:
        return "dim"
    return "onoff"


def look_params(
    look: Look,
    modes: Iterable[str] | None,
    min_kelvin: float | None,
    max_kelvin: float | None,
    kelvin_to_hs: Callable[[float], tuple[float, float]],
) -> dict[str, Any]:
    """light.turn_on parameters for a light, using only what it supports."""
    cap = light_capability(modes)
    params: dict[str, Any] = {}
    if cap == "onoff":
        return params
    params["brightness_pct"] = max(1, min(100, int(look.brightness_pct)))
    if cap == "white":
        k = float(look.kelvin)
        if min_kelvin:
            k = max(k, float(min_kelvin))
        if max_kelvin:
            k = min(k, float(max_kelvin))
        params["color_temp_kelvin"] = int(round(k))
    elif cap == "color":
        h, s = kelvin_to_hs(look.kelvin)
        params["hs_color"] = (round(h, 2), round(s, 2))
    return params


def looks_like_night(attrs: dict[str, Any], night: Look, day: Look) -> bool:
    """A light that came on in daytime still wearing last night's look."""
    bri = attrs.get("brightness")
    if isinstance(bri, (int, float)) and bri <= round(night.brightness_pct * 2.55) + 13:
        return True
    k = attrs.get("color_temp_kelvin")
    return (
        isinstance(k, (int, float))
        and night.kelvin + 500 < day.kelvin
        and k <= night.kelvin + 300
    )


def should_restyle(mode: Mode, attrs: dict[str, Any], night: Look, day: Look) -> bool:
    """Whether to restyle a light that was just switched on by someone else.

    At night every light is pulled down to the night look. In the day a light
    is only restyled if it came back on dim and warm from the night before, so
    scenes and deliberate choices are left alone.
    """
    if mode is Mode.NIGHT:
        return True
    return looks_like_night(attrs, night, day)


# ------------------------------------------------------------------ schedule


def scheduled_time(
    mode: Mode,
    day: date,
    at: time | None,
    weekend_at: time | None = None,
    days_off: frozenset[int] | set[int] = frozenset(),
) -> time | None:
    """The time a scheduled switch happens on ``day`` (None: no switch that day).

    Weekend times follow the days off (``date.weekday()`` numbers, Monday 0):
    a morning uses the weekend time when that day is a day off, and a night
    uses it when the *next* day is one, so Friday and Saturday nights run late
    and Saturday and Sunday mornings start late. A weekend time only applies
    while the schedule itself is on (``at`` set).
    """
    if at is None:
        return None
    if weekend_at is None or not days_off:
        return at
    check = day if mode is Mode.DAY else day + timedelta(days=1)
    return weekend_at if check.weekday() in days_off else at


def last_scheduled_event(
    since: datetime,
    now: datetime,
    night_at: time | None,
    morning_at: time | None,
    weekend_night_at: time | None = None,
    weekend_morning_at: time | None = None,
    days_off: frozenset[int] | set[int] = frozenset(),
) -> tuple[Mode, datetime] | None:
    """The latest scheduled switch in (since, now], if any."""
    if since >= now or (night_at is None and morning_at is None):
        return None
    tz = now.tzinfo
    best: tuple[Mode, datetime] | None = None
    start: date = (since - timedelta(days=1)).date()
    days = min((now.date() - start).days, 400)
    for i in range(days + 1):
        day = start + timedelta(days=i)
        for mode, base, weekend_at in (
            (Mode.NIGHT, night_at, weekend_night_at),
            (Mode.DAY, morning_at, weekend_morning_at),
        ):
            at = scheduled_time(mode, day, base, weekend_at, days_off)
            if at is None:
                continue
            when = datetime.combine(day, at, tzinfo=tz)
            if since < when <= now and (best is None or when > best[1]):
                best = (mode, when)
    return best


# ------------------------------------------------------------- motion lights


@dataclass
class MotionZone:
    zone_id: str
    name: str
    sensors: list[str]
    lights: list[str]
    off_minutes: float
    modes: frozenset[Mode] = frozenset({Mode.NIGHT})  # when motion turns lights on
    lux_sensor: str | None = None  # light-level sensor; bright rooms aren't lit
    lux_level: float | None = None


def light_level(state: str | None) -> float | None:
    """A light sensor's reading, or None if it has none."""
    try:
        value = float(state)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return value if value == value else None  # NaN


def bright_enough(zone: MotionZone, reading: float | None) -> bool:
    """True if the zone's room is already bright, so motion needn't light it.

    No sensor, no reading (unavailable) or no level: not bright, so the
    lights work as if there were no sensor at all.
    """
    if not zone.lux_sensor or reading is None or zone.lux_level is None:
        return False
    return reading >= zone.lux_level


@dataclass
class MotionLights:
    """Tracks which lights motion turned on, and when they go back off.

    Lights go off ``off_minutes`` after the last motion activity in their zone
    (motion starting or clearing). A sensor stuck 'on' therefore can't keep
    lights on all night. Lights someone else turned on are never owned, and a
    light someone turns off is forgotten.
    """

    owned: dict[str, str] = field(default_factory=dict)  # light -> zone_id
    deadline: dict[str, datetime] = field(default_factory=dict)  # zone_id -> when

    def motion(
        self,
        zone: MotionZone,
        now: datetime,
        is_on: Callable[[str], bool | None],
        skip: set[str] | frozenset[str] = frozenset(),
    ) -> list[str]:
        """Motion seen: lights to switch on (only ones that are off)."""
        to_on: list[str] = []
        for light in zone.lights:
            if light in skip:
                continue
            state = is_on(light)
            if state is False:
                to_on.append(light)
                self.owned[light] = zone.zone_id
            elif state is True and light in self.owned:
                self.owned[light] = zone.zone_id  # keep it on for this zone too
        if to_on or self.zone_lights(zone.zone_id):
            self.deadline[zone.zone_id] = now + timedelta(minutes=zone.off_minutes)
        return to_on

    def activity(self, zone: MotionZone, now: datetime) -> None:
        """Motion cleared (or re-seen): restart the zone's countdown."""
        if self.zone_lights(zone.zone_id):
            self.deadline[zone.zone_id] = now + timedelta(minutes=zone.off_minutes)

    def light_off(self, light: str) -> None:
        zone_id = self.owned.pop(light, None)
        if zone_id and not self.zone_lights(zone_id):
            self.deadline.pop(zone_id, None)

    def zone_lights(self, zone_id: str) -> list[str]:
        return [light for light, z in self.owned.items() if z == zone_id]

    def due(self, now: datetime) -> dict[str, list[str]]:
        """Zones whose countdown ran out, with the lights to switch off."""
        out: dict[str, list[str]] = {}
        for zone_id, when in list(self.deadline.items()):
            if when <= now:
                del self.deadline[zone_id]
                lights = self.zone_lights(zone_id)
                for light in lights:
                    del self.owned[light]
                if lights:
                    out[zone_id] = lights
        return out

    def forget_zones(self, valid: set[str]) -> None:
        """Drop state for zones that no longer exist."""
        for light, z in list(self.owned.items()):
            if z not in valid:
                del self.owned[light]
        for z in list(self.deadline):
            if z not in valid:
                del self.deadline[z]

    def release_zones(self, zone_ids: set[str]) -> None:
        """Hand back these zones' lights (they stay on, no countdown)."""
        for light, z in list(self.owned.items()):
            if z in zone_ids:
                del self.owned[light]
        for z in zone_ids:
            self.deadline.pop(z, None)

    def release(self) -> None:
        """Hand everything back (lights stay as they are)."""
        self.owned.clear()
        self.deadline.clear()

    def export(self) -> dict[str, Any]:
        return {
            "owned": dict(self.owned),
            "deadline": {z: d.isoformat() for z, d in self.deadline.items()},
        }

    @classmethod
    def from_export(cls, data: Any) -> MotionLights:
        out = cls()
        if not isinstance(data, dict):
            return out
        owned = data.get("owned")
        if isinstance(owned, dict):
            out.owned = {str(k): str(v) for k, v in owned.items()}
        deadline = data.get("deadline")
        if isinstance(deadline, dict):
            for z, d in deadline.items():
                try:
                    out.deadline[str(z)] = datetime.fromisoformat(d)
                except (TypeError, ValueError):
                    continue
        return out


def parse_dt(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None
