"""End-to-end tests against a real Home Assistant instance."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.day_night_lighting.const import DOMAIN

pytest_plugins = ["pytest_homeassistant_custom_component"]

EVENING = "2026-11-23 21:00:00-08:00"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def _light(hass, entity_id, state="on", modes=("color_temp",), brightness=255, kelvin=4000, **extra):
    attrs = {"supported_color_modes": list(modes), "min_color_temp_kelvin": 2000, "max_color_temp_kelvin": 6500,
             "supported_features": 32, "friendly_name": entity_id.split(".")[1]}
    if state == "on":
        attrs["brightness"] = brightness
        if "color_temp" in modes:
            attrs["color_temp_kelvin"] = kelvin
    attrs.update(extra)
    hass.states.async_set(entity_id, state, attrs, context=Context())


def _house(hass):
    _light(hass, "light.kitchen")                                  # tunable white, on
    _light(hass, "light.lamp", modes=("hs",))                       # colour, on
    _light(hass, "light.hall", state="off", modes=("brightness",))  # dimmer, off
    _light(hass, "light.stairs", state="off")                       # off
    _light(hass, "light.bedroom")                                   # main bedroom, on
    _light(hass, "light.porch")                                     # on/off, on
    hass.states.async_set("binary_sensor.hall_motion", "off", {"device_class": "motion"})
    hass.states.async_set("media_player.living_tv", "playing")
    hass.states.async_set("media_player.bedroom_tv", "off")


async def _setup(hass, *, schedule=False, voice=False, tv_on_schedule=False):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"name": "House lights", "styled_lights": ["light.kitchen", "light.lamp", "light.porch", "light.bedroom"],
         "never_touch": ["light.bedroom"], "restyle_on_turn_on": True, "transition": 2},
    )
    assert result["step_id"] == "looks"
    looks = {"night_brightness": 60, "night_kelvin": 2200, "day_brightness": 50, "day_kelvin": 4000}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], looks)
    assert result["errors"] == {"base": "night_brighter"}
    looks.update(night_brightness=20, day_brightness=100)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], looks)
    assert result["step_id"] == "schedule"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"night_at_time": schedule, "night_time": "22:30:00", "morning_at_time": schedule,
         "morning_time": "06:30:00", "goodnight_off": ["light.porch", "light.bedroom"]},
    )
    assert result["step_id"] == "voice_tv"
    voice_tv = {"voice_enabled": voice, "night_phrases": ["Good night!", "good morning"], "morning_phrases": ["good morning"],
                "tvs": ["media_player.living_tv", "media_player.bedroom_tv"], "tv_minutes": 60,
                "tv_on_schedule": tv_on_schedule}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], voice_tv)
    assert result["errors"] == {"base": "phrase_clash"}
    voice_tv["night_phrases"] = ["Good night!", "goodnight"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], voice_tv)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.options["night_phrases"] == ["good night", "goodnight"]

    result = await hass.config_entries.subentries.async_init((entry.entry_id, "zone"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "First floor", "motion_sensors": ["binary_sensor.hall_motion"],
         "lights": ["light.hall", "light.stairs", "light.bedroom"], "off_minutes": 45},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return entry


def _by_entity(calls):
    return {c.data["entity_id"]: c.data for c in calls}


async def test_good_night_motion_and_tv_timer(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(EVENING)
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    tv_off = async_mock_service(hass, "media_player", "turn_off")
    _house(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    assert hass.states.get("select.house_lights_mode").state == "day"
    assert not on

    await hass.services.async_call("button", "press", {"entity_id": "button.house_lights_good_night"}, blocking=True)
    assert hass.states.get("select.house_lights_mode").state == "night"
    calls = _by_entity(on)
    assert calls["light.kitchen"] == {"entity_id": "light.kitchen", "brightness_pct": 20,
                                      "color_temp_kelvin": 2200, "transition": 2}
    assert calls["light.lamp"]["hs_color"] and calls["light.lamp"]["brightness_pct"] == 20
    assert "light.bedroom" not in calls          # never touched
    assert "light.hall" not in calls             # off lights stay off
    assert [x.data["entity_id"] for x in off] == ["light.porch"]
    tv_at = hass.states.get("sensor.house_lights_tvs_turn_off_at").state
    assert dt_util.parse_datetime(tv_at) == dt_util.now() + timedelta(minutes=60)

    # Motion at night: off lights in the zone come on dim, except the bedroom
    on.clear()
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    calls = _by_entity(on)
    assert set(calls) == {"light.hall", "light.stairs"}
    assert calls["light.hall"] == {"entity_id": "light.hall", "brightness_pct": 20, "transition": 2}
    assert hass.states.get("binary_sensor.first_floor_motion_lights_lights_on_from_motion").state == "on"
    _light(hass, "light.hall", brightness=51, modes=("brightness",))
    _light(hass, "light.stairs", brightness=51, kelvin=2200)
    await hass.async_block_till_done()
    assert set(_by_entity(on)) == {"light.hall", "light.stairs"}  # our own turn-on isn't restyled again

    # Motion clears; someone switches the stairs off by hand
    freezer.tick(60)
    hass.states.async_set("binary_sensor.hall_motion", "off", {"device_class": "motion"})
    _light(hass, "light.stairs", state="off")
    await hass.async_block_till_done()
    assert c.motion.owned == {"light.hall": next(iter(entry.subentries))}

    # 45 minutes after the last motion the hall goes off
    freezer.tick(timedelta(minutes=44))
    await c.async_tick()
    assert len(off) == 1
    freezer.tick(timedelta(minutes=2))
    await c.async_tick()
    assert [x.data["entity_id"] for x in off] == ["light.porch", "light.hall"]
    assert hass.states.get("binary_sensor.first_floor_motion_lights_lights_on_from_motion").state == "off"

    # TV sleep timer: only the TV that's still on
    freezer.tick(timedelta(minutes=15))
    await c.async_tick()
    assert [x.data["entity_id"] for x in tv_off] == ["media_player.living_tv"]
    assert hass.states.get("sensor.house_lights_tvs_turn_off_at").state == "unknown"


async def test_restyle_on_turn_on_and_morning(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(EVENING)
    on = async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    _house(hass)
    entry = await _setup(hass)
    c = entry.runtime_data
    await c.async_good_night("test")
    on.clear()

    # Someone switches the kitchen on at full brightness at night -> pulled down
    _light(hass, "light.kitchen", state="off")
    await hass.async_block_till_done()
    freezer.tick(30)
    _light(hass, "light.kitchen", brightness=255)
    await hass.async_block_till_done()
    assert _by_entity(on)["light.kitchen"]["brightness_pct"] == 20
    # The bedroom (never touch) is left alone
    _light(hass, "light.bedroom", state="off")
    _light(hass, "light.bedroom", brightness=255)
    await hass.async_block_till_done()
    assert "light.bedroom" not in _by_entity(on)

    # Motion turns something on, then good morning: it stays on and is brightened
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    _light(hass, "light.hall", brightness=51, modes=("brightness",))
    on.clear()
    await hass.services.async_call("button", "press", {"entity_id": "button.house_lights_good_morning"}, blocking=True)
    calls = _by_entity(on)
    assert calls["light.hall"] == {"entity_id": "light.hall", "brightness_pct": 100, "transition": 2}
    assert calls["light.kitchen"]["color_temp_kelvin"] == 4000
    assert not c.motion.owned
    assert c.tv_deadline is None

    # Daytime: a scene at full brightness is left alone, a light still dim from last night is fixed
    on.clear()
    freezer.tick(60)
    _light(hass, "light.kitchen", state="off")
    _light(hass, "light.kitchen", brightness=255, kelvin=3000)
    _light(hass, "light.lamp", state="off", modes=("hs",))
    _light(hass, "light.lamp", modes=("hs",), brightness=40)
    await hass.async_block_till_done()
    assert set(_by_entity(on)) == {"light.lamp"}

    # Motion during the day does nothing
    on.clear()
    hass.states.async_set("binary_sensor.hall_motion", "off", {"device_class": "motion"})
    _light(hass, "light.stairs", state="off")
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert not on


async def test_schedule_and_switches(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-11-23 22:29:50-08:00")
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    _house(hass)
    entry = await _setup(hass, schedule=True)
    c = entry.runtime_data
    assert c.mode.value == "day"
    freezer.tick(30)
    await c.async_tick()
    assert c.mode.value == "night" and c.mode_source == "schedule"
    assert c.tv_deadline is None  # timer only on good night unless enabled

    # Config switches: an area-wide "turn off" (e.g. from Google Home) leaves them alone
    area = ar.async_get(hass).async_create("Living room")
    ent_reg = er.async_get(hass)
    for key in ("automatic_control", "motion_lights"):
        ent_reg.async_update_entity(f"switch.house_lights_{key}", area_id=area.id)
    await hass.services.async_call("switch", "turn_off", {"area_id": area.id}, blocking=True)
    assert c.enabled and c.motion_enabled

    # Turned off by name: a pause, noted with who did it ...
    user = await hass.auth.async_create_user("Home Assistant Link")
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.house_lights_automatic_control"},
                                   blocking=True, context=Context(user_id=user.id))
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.house_lights_motion_lights"},
                                   blocking=True, context=Context(user_id=user.id))
    assert not c.enabled and not c.motion_enabled
    assert "Automatic control off until the next scheduled morning or night by Home Assistant Link" in c.activity[1]
    freezer.move_to("2026-11-23 23:30:00-08:00")
    await c.async_tick()
    assert c.paused
    # ... until the next scheduled switch, which brings both back on and runs as usual
    freezer.move_to("2026-11-24 06:31:00-08:00")
    await c.async_tick()
    assert c.enabled and c.motion_enabled and c.mode.value == "day"
    assert hass.states.get("switch.house_lights_automatic_control").state == "on"
    assert any("back on: scheduled morning" in x for x in c.activity)

    # Good morning / good night also end a pause
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.house_lights_motion_lights"}, blocking=True)
    await c.async_good_morning("voice")
    assert c.motion_enabled

    # Restart-safe: state and the activity log survive a reload, missed events are caught up
    activity = list(c.activity)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    c = entry.runtime_data
    assert c.mode.value == "day" and list(c.activity) == activity
    freezer.move_to("2026-11-24 23:00:00-08:00")
    await c.async_tick()
    assert c.mode.value == "night"

    # Numbers change the look live
    await hass.services.async_call("number", "set_value",
                                   {"entity_id": "number.house_lights_night_brightness", "value": 10}, blocking=True)
    await hass.async_block_till_done()
    assert entry.runtime_data is c and c.night_look.brightness_pct == 10

    # Setup check
    state = hass.states.get("sensor.house_lights_setup_check")
    report = "\n".join(state.attributes["report"])
    assert "light.bedroom is on the never-touch list" in report or "never-touch" in report
    assert "Voice commands are switched off" in report
    await hass.services.async_call("button", "press", {"entity_id": "button.house_lights_run_setup_check"}, blocking=True)


async def test_voice_good_night(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(EVENING)
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    _house(hass)
    entry = await _setup(hass, voice=True)
    c = entry.runtime_data
    assert c.voice_status == "listening", c.voice_error

    from homeassistant.components import conversation

    await conversation.async_converse(hass, "Good night", None, Context(), language="en")
    await hass.async_block_till_done()
    assert c.mode.value == "night" and c.mode_source == "voice"
    assert c.tv_deadline is not None
    await conversation.async_converse(hass, "good morning", None, Context(), language="en")
    await hass.async_block_till_done()
    assert c.mode.value == "day"


async def test_options_and_missing_entities(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(EVENING)
    async_mock_service(hass, "light", "turn_on")
    entry = await _setup(hass)  # no entities exist at all
    c = entry.runtime_data
    await c.async_good_night("test")  # must not raise
    level, lines = c.setup_report()
    assert level == "problem"
    assert any("light.kitchen not found" in x for x in lines)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "schedule"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"night_at_time": True, "night_time": "22:00:00", "morning_at_time": True, "morning_time": "22:00:00"},
    )
    assert result["errors"] == {"base": "same_time"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"night_at_time": True, "night_time": "22:00:00", "morning_at_time": True, "morning_time": "06:00:00"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["goodnight_off"] == []
    assert entry.options["night_kelvin"] == 2200
    assert entry.options["weekend_times"] is False

    # Days off: needs at least one day, and different night/morning times
    sched = {"night_at_time": True, "night_time": "22:00:00", "morning_at_time": True, "morning_time": "06:00:00",
             "weekend_times": True, "weekend_days": [], "weekend_night_time": "23:30:00",
             "weekend_morning_time": "08:30:00"}
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "schedule"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], sched)
    assert result["errors"] == {"base": "no_days_off"}
    sched.update(weekend_days=["sat", "sun"], weekend_morning_time="23:30:00")
    result = await hass.config_entries.options.async_configure(result["flow_id"], sched)
    assert result["errors"] == {"base": "same_time"}
    sched["weekend_morning_time"] = "08:30:00"
    result = await hass.config_entries.options.async_configure(result["flow_id"], sched)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["weekend_days"] == ["sat", "sun"]
    _, lines = entry.runtime_data.setup_report()
    assert any("Days off (Sat, Sun): night at 23:30 the evening before and morning at 08:30" in x for x in lines)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_weekend_sleep_in(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-11-28 06:00:00-08:00")  # Saturday, before the weekday morning time
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    _house(hass)
    entry = await _setup(hass, schedule=True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "weekend_times": True, "weekend_days": ["sat", "sun"],
                        "weekend_night_time": "23:30:00", "weekend_morning_time": "08:30:00"})
    await hass.async_block_till_done()
    c = entry.runtime_data
    await c.async_good_night("test")
    freezer.move_to("2026-11-28 06:31:00-08:00")
    await c.async_tick()
    assert c.mode.value == "night"  # no 06:30 switch on a Saturday
    freezer.move_to("2026-11-28 08:31:00-08:00")
    await c.async_tick()
    assert c.mode.value == "day" and c.mode_source == "schedule"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_bedroom_zone_day_only(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-11-23 14:00:00-08:00")
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    _house(hass)
    _light(hass, "light.guest_room", state="off")
    hass.states.async_set("binary_sensor.guest_motion", "off", {"device_class": "motion"})
    entry = await _setup(hass)
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "zone"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Guest bedroom", "motion_sensors": ["binary_sensor.guest_motion"],
         "lights": ["light.guest_room"], "active": "day", "off_minutes": 20},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    c = entry.runtime_data

    # Day: motion lights the bedroom (day look) and the hallway zone stays dark
    hass.states.async_set("binary_sensor.guest_motion", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert set(_by_entity(on)) == {"light.guest_room"}
    assert _by_entity(on)["light.guest_room"]["brightness_pct"] == 100
    _light(hass, "light.guest_room", brightness=255)
    hass.states.async_set("binary_sensor.guest_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.hall_motion", "off", {"device_class": "motion"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=21))
    await c.async_tick()
    assert [x.data["entity_id"] for x in off] == ["light.guest_room"]
    _light(hass, "light.guest_room", state="off")

    # Night: someone asleep in there -> motion never turns it on; the hallway works
    await c.async_good_night("test")
    on.clear()
    hass.states.async_set("binary_sensor.guest_motion", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert "light.guest_room" not in _by_entity(on)
    assert "light.hall" in _by_entity(on)
    report = "\n".join(c.setup_report()[1])
    assert "Guest bedroom: turns on 1 light(s) in the day only (never at night)" in report


async def test_light_sensor_skips_bright_rooms(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-11-23 13:00:00-08:00")
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    _house(hass)
    _light(hass, "light.office", state="off")
    hass.states.async_set("binary_sensor.office_motion", "off", {"device_class": "motion"})
    lux = {"device_class": "illuminance", "unit_of_measurement": "lx"}
    hass.states.async_set("sensor.office_lux", "400", lux)
    entry = await _setup(hass)
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "zone"), context={"source": SOURCE_USER})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"name": "Office", "motion_sensors": ["binary_sensor.office_motion"], "lights": ["light.office"],
         "active": "always", "off_minutes": 20, "illuminance_sensor": "sensor.office_lux", "illuminance_level": 100},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    c = entry.runtime_data
    assert "(sensor.office_lux) reads 400 lx; bright enough, motion leaves the lights off (level 100 lx)" in "\n".join(c.setup_report()[1])

    async def motion(state: str) -> None:
        hass.states.async_set("binary_sensor.office_motion", state, {"device_class": "motion"})
        await hass.async_block_till_done()

    # Sunny afternoon: motion leaves the light off (logged once)
    await motion("on")
    await motion("off")
    await motion("on")
    assert not on
    assert sum("bright enough" in a for a in c.activity) == 1

    # Clouds roll in while someone's still there: the light comes on
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set("sensor.office_lux", "30", lux)
    await hass.async_block_till_done()
    assert set(_by_entity(on)) == {"light.office"}
    _light(hass, "light.office", brightness=255)
    # Our own light brightens the room; motion just keeps it on
    hass.states.async_set("sensor.office_lux", "300", lux)
    await motion("off")
    await motion("on")
    assert len(on) == 1

    # Countdown ends with the sensor stuck on; the room going dark again
    # must not bring the light straight back
    freezer.tick(timedelta(minutes=21))
    await c.async_tick()
    assert [x.data["entity_id"] for x in off] == ["light.office"]
    _light(hass, "light.office", state="off")
    hass.states.async_set("sensor.office_lux", "20", lux)
    await hass.async_block_till_done()
    assert len(on) == 1

    # Sensor unavailable: motion works as if there were no sensor
    hass.states.async_set("sensor.office_lux", "unavailable", lux)
    await motion("off")
    await motion("on")
    assert len(on) == 2
    report = "\n".join(c.setup_report()[1])
    assert "motion turns the lights on whatever the light level" in report
