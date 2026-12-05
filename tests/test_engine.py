"""Unit tests for the pure engine."""

from datetime import datetime, time, timedelta, timezone

from custom_components.day_night_lighting.engine import (
    Look,
    MotionLights,
    MotionZone,
    Mode,
    last_scheduled_event,
    light_capability,
    look_params,
    should_restyle,
)

TZ = timezone(timedelta(hours=-8))
NIGHT, DAY = Look(20, 2200), Look(100, 4000)


def hs(k):
    return (30.0, 70.0)


def test_capabilities_and_params():
    assert light_capability(["color_temp", "hs"]) == "white"
    assert light_capability(["rgb"]) == "color"
    assert light_capability(["brightness"]) == "dim"
    assert light_capability(["onoff"]) == "onoff"
    assert light_capability(None) == "onoff"

    assert look_params(NIGHT, ["color_temp"], 2700, 6500, hs) == {"brightness_pct": 20, "color_temp_kelvin": 2700}
    assert look_params(NIGHT, ["color_temp", "xy"], 2000, 6500, hs) == {"brightness_pct": 20, "color_temp_kelvin": 2200}
    assert look_params(NIGHT, ["hs"], None, None, hs) == {"brightness_pct": 20, "hs_color": (30.0, 70.0)}
    assert look_params(NIGHT, ["brightness"], None, None, hs) == {"brightness_pct": 20}
    assert look_params(NIGHT, ["onoff"], None, None, hs) == {}


def test_restyle_rules():
    assert should_restyle(Mode.NIGHT, {"brightness": 255}, NIGHT, DAY)
    assert not should_restyle(Mode.DAY, {"brightness": 255, "color_temp_kelvin": 4000}, NIGHT, DAY)
    assert should_restyle(Mode.DAY, {"brightness": 51}, NIGHT, DAY)  # still at 20 %
    assert should_restyle(Mode.DAY, {"brightness": 200, "color_temp_kelvin": 2200}, NIGHT, DAY)
    assert not should_restyle(Mode.DAY, {}, NIGHT, DAY)


def test_schedule_events():
    night, morning = time(22, 30), time(6, 30)
    since = datetime(2026, 11, 23, 22, 0, tzinfo=TZ)
    now = datetime(2026, 11, 23, 22, 31, tzinfo=TZ)
    assert last_scheduled_event(since, now, night, morning) == (Mode.NIGHT, datetime(2026, 11, 23, 22, 30, tzinfo=TZ))
    # nothing between ticks
    assert last_scheduled_event(now, now + timedelta(seconds=30), night, morning) is None
    # down overnight: latest event wins
    later = datetime(2026, 11, 24, 9, 0, tzinfo=TZ)
    assert last_scheduled_event(since, later, night, morning)[0] is Mode.DAY
    # disabled
    assert last_scheduled_event(since, later, None, None) is None
    assert last_scheduled_event(since, later, night, None)[0] is Mode.NIGHT


def _zone(off=45):
    return MotionZone("z1", "First floor", ["binary_sensor.hall"], ["light.a", "light.b", "light.c"], off)


def test_motion_turns_on_only_off_lights_and_times_out():
    t0 = datetime(2026, 11, 24, 2, 0, tzinfo=TZ)
    m = MotionLights()
    states = {"light.a": False, "light.b": True, "light.c": None}
    assert m.motion(_zone(), t0, states.get) == ["light.a"]
    assert m.owned == {"light.a": "z1"}
    assert m.deadline["z1"] == t0 + timedelta(minutes=45)
    # motion clears 2 min later: countdown restarts
    m.activity(_zone(), t0 + timedelta(minutes=2))
    assert m.due(t0 + timedelta(minutes=46)) == {}
    assert m.due(t0 + timedelta(minutes=47)) == {"z1": ["light.a"]}
    assert not m.owned and not m.deadline


def test_manual_off_forgets_and_roundtrip():
    t0 = datetime(2026, 11, 24, 2, 0, tzinfo=TZ)
    m = MotionLights()
    m.motion(_zone(), t0, {"light.a": False, "light.b": False}.get, skip={"light.b"})
    assert m.owned == {"light.a": "z1"}
    m2 = MotionLights.from_export(m.export())
    assert m2.owned == m.owned and m2.deadline == m.deadline
    m.light_off("light.a")
    assert not m.owned and not m.deadline
    assert MotionLights.from_export("garbage").owned == {}
    assert MotionLights.from_export({"owned": {"x": "z"}, "deadline": {"z": "nope"}}).deadline == {}
    m2.forget_zones(set())
    assert not m2.owned and not m2.deadline


def test_no_lights_no_countdown():
    t0 = datetime(2026, 11, 24, 2, 0, tzinfo=TZ)
    m = MotionLights()
    assert m.motion(_zone(), t0, {"light.a": True, "light.b": True, "light.c": True}.get) == []
    assert not m.deadline


def test_light_level_and_bright_enough() -> None:
    from custom_components.day_night_lighting.engine import bright_enough, light_level

    assert light_level("123.5") == 123.5
    assert light_level("unavailable") is None
    assert light_level(None) is None
    assert light_level("nan") is None
    zone = MotionZone("z", "Z", ["s"], ["l"], 45, lux_sensor="sensor.lux", lux_level=100)
    assert bright_enough(zone, 100)
    assert not bright_enough(zone, 99)
    assert not bright_enough(zone, None)
    assert not bright_enough(MotionZone("z", "Z", ["s"], ["l"], 45, lux_level=100), 500)


def test_weekend_schedule():
    night, morning = time(22, 30), time(6, 30)
    wk = dict(weekend_night_at=time(23, 30), weekend_morning_at=time(8, 30), days_off=frozenset({5, 6}))  # Sat, Sun
    fri = datetime(2026, 11, 27, 22, 0, tzinfo=TZ)  # a Friday
    # Friday night is the night before a day off: the 22:30 switch doesn't happen
    assert last_scheduled_event(fri, fri.replace(hour=23), night, morning, **wk) is None
    assert last_scheduled_event(fri, fri.replace(hour=23, minute=31), night, morning, **wk)[0] is Mode.NIGHT
    # Saturday morning: not at 06:30, at 08:30
    sat = datetime(2026, 11, 28, 6, 0, tzinfo=TZ)
    assert last_scheduled_event(sat, sat.replace(hour=7), night, morning, **wk) is None
    assert last_scheduled_event(sat, sat.replace(hour=8, minute=31), night, morning, **wk) == (
        Mode.DAY, datetime(2026, 11, 28, 8, 30, tzinfo=TZ))
    # Sunday night: Monday is a workday, so 22:30
    sun = datetime(2026, 11, 29, 22, 0, tzinfo=TZ)
    assert last_scheduled_event(sun, sun.replace(minute=31), night, morning, **wk)[0] is Mode.NIGHT
    # Monday morning back to 06:30
    mon = datetime(2026, 11, 30, 6, 0, tzinfo=TZ)
    assert last_scheduled_event(mon, mon.replace(minute=31), night, morning, **wk)[0] is Mode.DAY
    # Weekend times don't switch on a schedule that's off
    assert last_scheduled_event(sat, sat.replace(hour=9), night, None, **wk) is None
    # Without days off, weekend times are ignored
    assert last_scheduled_event(sat, sat.replace(hour=7), night, morning, time(23, 30), time(8, 30))[0] is Mode.DAY
