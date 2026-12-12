"""Controller for Day & Night Lighting.

Event driven: it reacts to motion sensors, lights being switched on/off, voice
commands, buttons and a 30-second tick (schedule, motion countdowns and the TV
sleep timer). The decisions themselves live in engine.py.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Iterable
from datetime import datetime, timedelta
import logging
import re
import time as monotime
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import Context, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import color as color_util, dt as dt_util

from .const import (
    COMMAND_TIMEOUT,
    CONF_DAY_BRIGHTNESS,
    CONF_DAY_KELVIN,
    CONF_ACTIVE,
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
    STORAGE_VERSION,
    SUBENTRY_ZONE,
    TICK_SECONDS,
    WEEKDAYS,
)
from .engine import (
    ZONE_ACTIVE,
    Look,
    MotionLights,
    MotionZone,
    Mode,
    bright_enough,
    last_scheduled_event,
    light_capability,
    light_level,
    look_params,
    parse_dt,
    should_restyle,
)

_LOGGER = logging.getLogger(__name__)

TRANSITION_FEATURE = 32  # LightEntityFeature.TRANSITION
TV_OFF_STATES = {"off", "standby", "unavailable", "unknown"}
FRESH_EVENT = timedelta(minutes=10)  # older schedule events are catch-up only
OWN_ECHO_SECONDS = 10
FLAG_NAMES = {"enabled": "Automatic control", "motion_enabled": "Motion lights"}  # pause switches


def clean_phrases(phrases: Iterable[Any] | None) -> list[str]:
    """Lower-case, punctuation-free, de-duplicated voice phrases."""
    out: list[str] = []
    for p in phrases or ():
        text = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(p).lower())).strip()
        if text and text not in out:
            out.append(text)
    return out


class LightingController(DataUpdateCoordinator[None]):
    """Owns mode, motion-light ownership, timers and all light commands."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.mode = Mode.DAY
        self.mode_source: str | None = None
        self.mode_changed: datetime | None = None
        self.motion = MotionLights()
        self.tv_deadline: datetime | None = None
        self.last_check: datetime | None = None
        self.enabled = True
        self.motion_enabled = True
        self.voice_status = "off"
        self.voice_error: str | None = None
        self.activity: deque[str] = deque(maxlen=20)
        self._our_contexts: deque[str] = deque(maxlen=300)
        self._commanded: dict[str, float] = {}
        self._live_update = False
        self._started = False
        self._lock = asyncio.Lock()
        self._bright_noted: set[str] = set()  # zones logged as 'bright enough'

    # ------------------------------------------------------------ settings

    def opt(self, key: str) -> Any:
        options = self.config_entry.options
        return options[key] if key in options else DEFAULTS[key]

    def set_live_option(self, key: str, value: Any) -> None:
        """Change an option from a number entity without reloading."""
        self._live_update = True
        self.hass.config_entries.async_update_entry(
            self.config_entry, options={**self.config_entry.options, key: value}
        )
        self.async_update_listeners()

    def consume_live_update(self) -> bool:
        live, self._live_update = self._live_update, False
        return live

    @property
    def night_look(self) -> Look:
        return Look(int(self.opt(CONF_NIGHT_BRIGHTNESS)), int(self.opt(CONF_NIGHT_KELVIN)))

    @property
    def day_look(self) -> Look:
        return Look(int(self.opt(CONF_DAY_BRIGHTNESS)), int(self.opt(CONF_DAY_KELVIN)))

    def look(self, mode: Mode | None = None) -> Look:
        return self.night_look if (mode or self.mode) is Mode.NIGHT else self.day_look

    @property
    def never_touch(self) -> set[str]:
        return set(self.opt(CONF_NEVER) or [])

    def zones(self) -> list[MotionZone]:
        out = []
        for sub in self.config_entry.subentries.values():
            if sub.subentry_type != SUBENTRY_ZONE:
                continue
            out.append(
                MotionZone(
                    zone_id=sub.subentry_id,
                    name=sub.title,
                    sensors=list(sub.data.get(CONF_SENSORS) or []),
                    lights=[x for x in sub.data.get(CONF_LIGHTS) or [] if x not in self.never_touch],
                    off_minutes=float(sub.data.get(CONF_OFF_MINUTES, DEFAULT_OFF_MINUTES)),
                    modes=ZONE_ACTIVE.get(sub.data.get(CONF_ACTIVE, "night"), ZONE_ACTIVE["night"]),
                    lux_sensor=sub.data.get(CONF_LUX_SENSOR) or None,
                    lux_level=float(sub.data.get(CONF_LUX_LEVEL, DEFAULT_LUX_LEVEL)),
                )
            )
        return out

    def zone(self, zone_id: str) -> MotionZone | None:
        return next((z for z in self.zones() if z.zone_id == zone_id), None)

    @property
    def styled_lights(self) -> list[str]:
        """Lights that follow the day/night look (styled list plus zone lights)."""
        out: list[str] = []
        for light in [*(self.opt(CONF_STYLED) or []), *(x for z in self.zones() for x in z.lights)]:
            if light not in out and light not in self.never_touch:
                out.append(light)
        return out

    def _times(self) -> tuple[Any, Any]:
        night = dt_util.parse_time(str(self.opt(CONF_NIGHT_TIME))) if self.opt(CONF_NIGHT_AT_TIME) else None
        morning = dt_util.parse_time(str(self.opt(CONF_MORNING_TIME))) if self.opt(CONF_MORNING_AT_TIME) else None
        return night, morning

    def _days_off(self) -> frozenset[int]:
        if not self.opt(CONF_WEEKEND):
            return frozenset()
        return frozenset(WEEKDAYS.index(d) for d in self.opt(CONF_WEEKEND_DAYS) or [] if d in WEEKDAYS)

    def _schedule(self) -> dict[str, Any]:
        """Arguments for last_scheduled_event: weekday times plus weekend ones."""
        night, morning = self._times()
        out: dict[str, Any] = {"night_at": night, "morning_at": morning}
        if days_off := self._days_off():
            out["days_off"] = days_off
            out["weekend_night_at"] = dt_util.parse_time(str(self.opt(CONF_WEEKEND_NIGHT_TIME)))
            out["weekend_morning_at"] = dt_util.parse_time(str(self.opt(CONF_WEEKEND_MORNING_TIME)))
        return out

    # ------------------------------------------------------------ lifecycle

    async def _async_update_data(self) -> None:
        return None

    async def async_load_state(self) -> None:
        try:
            data = await self.store.async_load() or {}
        except Exception:  # noqa: BLE001 - corrupt storage must not block setup
            _LOGGER.warning("Saved state could not be read; starting fresh")
            data = {}
        if not isinstance(data, dict):
            data = {}
        try:
            self.mode = Mode(data.get("mode", Mode.DAY))
        except ValueError:
            self.mode = Mode.DAY
        self.mode_source = data.get("mode_source")
        self.mode_changed = parse_dt(data.get("mode_changed"))
        self.motion = MotionLights.from_export(data.get("motion"))
        if isinstance(saved := data.get("activity"), list):
            self.activity.extend(str(x) for x in saved[: self.activity.maxlen])
        self.motion.forget_zones({z.zone_id for z in self.zones()})
        self.tv_deadline = parse_dt(data.get("tv_deadline"))
        self.last_check = parse_dt(data.get("last_check"))
        if self.last_check is None:
            # First run: take the mode the schedule says it should be, quietly.
            now = dt_util.now()
            if ev := last_scheduled_event(now - timedelta(days=2), now, **self._schedule()):
                self.mode, self.mode_source, self.mode_changed = ev[0], "schedule", ev[1]
            self.last_check = now

    def _save(self) -> None:
        self.store.async_delay_save(self._export, 1)

    def _export(self) -> dict[str, Any]:
        return {
            "mode": self.mode.value,
            "mode_source": self.mode_source,
            "mode_changed": self.mode_changed.isoformat() if self.mode_changed else None,
            "motion": self.motion.export(),
            "tv_deadline": self.tv_deadline.isoformat() if self.tv_deadline else None,
            "last_check": self.last_check.isoformat() if self.last_check else None,
            "activity": list(self.activity),
        }

    async def async_start(self) -> None:
        """Hook up listeners once Home Assistant has started."""
        entry = self.config_entry
        sensors = sorted({s for z in self.zones() for s in z.sensors})
        if sensors:
            entry.async_on_unload(async_track_state_change_event(self.hass, sensors, self._on_motion_event))
        lux_sensors = sorted({z.lux_sensor for z in self.zones() if z.lux_sensor})
        if lux_sensors:
            entry.async_on_unload(async_track_state_change_event(self.hass, lux_sensors, self._on_lux_event))
        lights = sorted(set(self.styled_lights))
        if lights:
            entry.async_on_unload(async_track_state_change_event(self.hass, lights, self._on_light_event))
        entry.async_on_unload(
            async_track_time_interval(self.hass, self._on_tick, timedelta(seconds=TICK_SECONDS))
        )
        await self._setup_voice()

        async def _started(_hass: HomeAssistant) -> None:
            self._started = True
            await self.async_tick()

        entry.async_on_unload(async_at_started(self.hass, _started))

    async def async_shutdown_state(self) -> None:
        await self.store.async_save(self._export())

    # ---------------------------------------------------------------- voice

    async def _setup_voice(self) -> None:
        if not self.opt(CONF_VOICE):
            self.voice_status, self.voice_error = "disabled", None
            return
        try:
            from homeassistant.helpers.trigger import (  # noqa: PLC0415
                async_initialize_triggers,
                async_validate_trigger_config,
            )

            for phrases, handler in (
                (clean_phrases(self.opt(CONF_NIGHT_PHRASES)), self._voice_night),
                (clean_phrases(self.opt(CONF_MORNING_PHRASES)), self._voice_morning),
            ):
                if not phrases:
                    continue
                conf = await async_validate_trigger_config(
                    self.hass, [{"platform": "conversation", "command": phrases}]
                )
                unsub = await async_initialize_triggers(
                    self.hass, conf, handler, DOMAIN, self.config_entry.title, _LOGGER.log
                )
                if unsub:
                    self.config_entry.async_on_unload(unsub)
            self.voice_status, self.voice_error = "listening", None
        except Exception as err:  # noqa: BLE001 - voice is optional
            _LOGGER.warning("Voice commands unavailable: %s", err)
            self.voice_status, self.voice_error = "unavailable", str(err) or type(err).__name__

    async def _voice_night(self, run_variables: Any, context: Any = None) -> None:
        await self.async_good_night("voice")

    async def _voice_morning(self, run_variables: Any, context: Any = None) -> None:
        await self.async_good_morning("voice")

    # ---------------------------------------------------------- mode changes

    async def async_good_night(self, source: str = "button") -> None:
        self._resume(f"good night ({source})")
        await self.async_set_mode(Mode.NIGHT, source, tv_timer=True, extras=True)

    async def async_good_morning(self, source: str = "button") -> None:
        self._resume(f"good morning ({source})")
        await self.async_set_mode(Mode.DAY, source, tv_timer=False, extras=True)

    # ------------------------------------------------------------ pausing

    @property
    def paused(self) -> bool:
        return not (self.enabled and self.motion_enabled)

    async def async_set_flag(self, flag: str, value: bool, context: Context | None = None) -> None:
        """A switch was flipped: note who did it (Google Home, a person, an automation)."""
        if bool(getattr(self, flag)) is not value:
            setattr(self, flag, value)
            who = await self._who(context)
            what = "on" if value else "off until the next scheduled morning or night"
            self._log(f"{FLAG_NAMES[flag]} {what}{f' by {who}' if who else ''}")
            if not value:
                _LOGGER.info("%s turned off%s", FLAG_NAMES[flag], f" by {who}" if who else "")
            self._save()
        self.async_update_listeners()

    async def _who(self, context: Context | None) -> str | None:
        if context is None:
            return None
        if context.user_id and (user := await self.hass.auth.async_get_user(context.user_id)):
            return user.name or "a user"
        if context.parent_id:
            return "an automation or script"
        return None

    def _resume(self, why: str) -> bool:
        """Undo a pause (both switches back on)."""
        if not self.paused:
            return False
        off = [name for flag, name in FLAG_NAMES.items() if not getattr(self, flag)]
        self.enabled = self.motion_enabled = True
        self._log(f"{' and '.join(off)} back on: {why}")
        self._save()
        self.async_update_listeners()
        return True

    async def async_set_mode(self, mode: Mode, source: str, *, tv_timer: bool, extras: bool) -> None:
        now = dt_util.now()
        async with self._lock:
            self.mode, self.mode_source, self.mode_changed = mode, source, now
            self._log(f"{'Night' if mode is Mode.NIGHT else 'Day'} mode ({source})")
            if mode is Mode.DAY:
                # Night-only motion lights now stay on like any other light;
                # zones that also work by day keep their countdown.
                self.motion.release_zones({z.zone_id for z in self.zones() if Mode.DAY not in z.modes})
                if self.tv_deadline:
                    self._log("TV sleep timer cancelled")
                self.tv_deadline = None
            await self._apply_look_to_on_lights()
            if mode is Mode.NIGHT and extras:
                await self._goodnight_off()
            if mode is Mode.NIGHT and tv_timer and self.opt(CONF_TVS):
                self.tv_deadline = now + timedelta(minutes=float(self.opt(CONF_TV_MINUTES)))
                self._log(f"TV sleep timer until {dt_util.as_local(self.tv_deadline):%H:%M}")
            self._save()
        self.async_update_listeners()

    async def async_cancel_tv_timer(self) -> None:
        if self.tv_deadline:
            self.tv_deadline = None
            self._log("TV sleep timer cancelled")
            self._save()
            self.async_update_listeners()

    async def _apply_look_to_on_lights(self) -> None:
        targets = [x for x in self.styled_lights if self._is_on(x)]
        await asyncio.gather(*(self._turn_on(x) for x in targets))

    async def _goodnight_off(self) -> None:
        targets = [
            x for x in self.opt(CONF_GOODNIGHT_OFF) or [] if x not in self.never_touch and self._is_on(x)
        ]
        if targets:
            self._log(f"Good night: turned off {len(targets)} light(s)")
        await asyncio.gather(*(self._turn_off(x) for x in targets))

    # ---------------------------------------------------------------- events

    @callback
    def _on_motion_event(self, event: Event[EventStateChangedData]) -> None:
        sensor = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None:
            return
        started = new.state == STATE_ON and (old is None or old.state != STATE_ON)
        cleared = new.state != STATE_ON and old is not None and old.state == STATE_ON
        if not (started or cleared):
            return
        self.config_entry.async_create_task(
            self.hass, self._handle_motion(sensor, started), f"{DOMAIN} motion"
        )

    async def _handle_motion(self, sensor: str, started: bool) -> None:
        now = dt_util.now()
        zones = [z for z in self.zones() if sensor in z.sensors]
        to_on: list[str] = []
        for zone in zones:
            if started and self._motion_works(zone):
                to_on.extend(self._motion_seen(zone, now, "Motion in"))
            else:
                self.motion.activity(zone, now)
        await asyncio.gather(*(self._turn_on(x) for x in dict.fromkeys(to_on)))
        self._save()
        self.async_update_listeners()

    def _motion_works(self, zone: MotionZone) -> bool:
        return self.enabled and self.motion_enabled and self.mode in zone.modes

    def _lux(self, zone: MotionZone) -> float | None:
        state = self.hass.states.get(zone.lux_sensor) if zone.lux_sensor else None
        return light_level(state.state) if state else None

    def _motion_seen(self, zone: MotionZone, now: datetime, why: str) -> list[str]:
        """Motion in a zone that's active now: lights to switch on."""
        if not self.motion.zone_lights(zone.zone_id):
            # Nothing on from us yet, so the sensor sees the room's own light.
            reading = self._lux(zone)
            if bright_enough(zone, reading):
                if zone.zone_id not in self._bright_noted:
                    self._bright_noted.add(zone.zone_id)
                    self._log(f"Motion in {zone.name}: bright enough ({reading:g}), lights left off")
                return []
        lights = self.motion.motion(zone, now, self._on_state)
        if lights:
            self._bright_noted.discard(zone.zone_id)
            self._log(f"{why} {zone.name}: on for {zone.off_minutes:g} min")
        return lights

    @callback
    def _on_lux_event(self, event: Event[EventStateChangedData]) -> None:
        """A room got dark while someone's still there: light it now."""
        sensor = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or old is None:
            return
        for zone in self.zones():
            if zone.lux_sensor != sensor:
                continue
            if not bright_enough(zone, light_level(old.state)) or bright_enough(zone, light_level(new.state)):
                continue
            self._bright_noted.discard(zone.zone_id)
            if self._recent_motion(zone):
                self.config_entry.async_create_task(
                    self.hass, self._handle_dark(zone.zone_id), f"{DOMAIN} dark"
                )

    def _recent_motion(self, zone: MotionZone) -> bool:
        """A sensor in the zone is on, and went on within the zone's off time.

        A sensor stuck on for longer doesn't count, so it can't bring the
        lights straight back after their countdown switched them off.
        """
        now = dt_util.utcnow()
        for sensor in zone.sensors:
            st = self.hass.states.get(sensor)
            if st is not None and st.state == STATE_ON and now - st.last_changed < timedelta(minutes=zone.off_minutes):
                return True
        return False

    async def _handle_dark(self, zone_id: str) -> None:
        zone = self.zone(zone_id)
        if zone is None or not self._motion_works(zone) or self.motion.zone_lights(zone_id):
            return
        lights = self._motion_seen(zone, dt_util.now(), "Got dark in")
        await asyncio.gather(*(self._turn_on(x) for x in lights))
        self._save()
        self.async_update_listeners()

    @callback
    def _on_light_event(self, event: Event[EventStateChangedData]) -> None:
        light = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None:
            return
        if new.state == "off":
            if light in self.motion.owned:
                self.motion.light_off(light)
                self._save()
                self.async_update_listeners()
            return
        if not (new.state == STATE_ON and old is not None and old.state == "off"):
            return
        if self._is_ours(new) or not self.enabled or not self.opt(CONF_RESTYLE):
            return
        if should_restyle(self.mode, dict(new.attributes), self.night_look, self.day_look):
            self.config_entry.async_create_task(
                self.hass, self._turn_on(light), f"{DOMAIN} restyle"
            )

    def _is_ours(self, state: State) -> bool:
        if state.context and state.context.id in self._our_contexts:
            return True
        sent = self._commanded.get(state.entity_id)
        return sent is not None and monotime.monotonic() - sent < OWN_ECHO_SECONDS

    # ------------------------------------------------------------------ tick

    async def _on_tick(self, now: datetime) -> None:
        await self.async_tick()

    async def async_tick(self) -> None:
        now = dt_util.now()
        changed = False
        since = self.last_check or now
        self.last_check = now
        ev = last_scheduled_event(since, now, **self._schedule())
        if ev and self._resume(f"scheduled {'night' if ev[0] is Mode.NIGHT else 'morning'}"):
            changed = True
        if self.enabled and ev:
            mode, when = ev
            if mode is not self.mode:
                fresh = now - when < FRESH_EVENT
                await self.async_set_mode(
                    mode,
                    "schedule",
                    tv_timer=fresh and bool(self.opt(CONF_TV_ON_SCHEDULE)),
                    extras=fresh,
                )
        if due := self.motion.due(now):
            changed = True
            for zone_id, lights in due.items():
                zone = self.zone(zone_id)
                off = [x for x in lights if self._is_on(x)]
                if off:
                    self._log(f"{zone.name if zone else 'Zone'}: motion lights off")
                await asyncio.gather(*(self._turn_off(x) for x in off))
        if self.tv_deadline and now >= self.tv_deadline:
            self.tv_deadline = None
            changed = True
            await self._tvs_off()
        self._save()
        if changed:
            self.async_update_listeners()

    async def _tvs_off(self) -> None:
        targets = []
        for entity_id in self.opt(CONF_TVS) or []:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state not in TV_OFF_STATES:
                targets.append(entity_id)
        self._log(f"TV sleep timer: turned off {len(targets)} TV(s)" if targets else "TV sleep timer: all TVs off already")
        await asyncio.gather(
            *(self._call(x.split(".", 1)[0], "turn_off", {"entity_id": x}) for x in targets)
        )

    # -------------------------------------------------------------- commands

    def _on_state(self, entity_id: str) -> bool | None:
        state = self.hass.states.get(entity_id)
        if state is None or state.state not in ("on", "off"):
            return None
        return state.state == "on"

    def _is_on(self, entity_id: str) -> bool:
        return self._on_state(entity_id) is True

    async def _turn_on(self, light: str, look: Look | None = None) -> bool:
        if light in self.never_touch:
            return False
        state = self.hass.states.get(light)
        attrs = dict(state.attributes) if state else {}
        params = look_params(
            look or self.look(),
            attrs.get("supported_color_modes"),
            attrs.get("min_color_temp_kelvin"),
            attrs.get("max_color_temp_kelvin"),
            color_util.color_temperature_to_hs,
        )
        transition = self.opt(CONF_TRANSITION)
        if transition and int(attrs.get("supported_features") or 0) & TRANSITION_FEATURE:
            params["transition"] = transition
        return await self._call("light", "turn_on", {"entity_id": light, **params})

    async def _turn_off(self, entity_id: str) -> bool:
        if entity_id in self.never_touch:
            return False
        domain = entity_id.split(".", 1)[0]
        return await self._call(domain, "turn_off", {"entity_id": entity_id})

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> bool:
        context = Context()
        self._our_contexts.append(context.id)
        if (entity_id := data.get("entity_id")) and isinstance(entity_id, str):
            self._commanded[entity_id] = monotime.monotonic()
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await self.hass.services.async_call(domain, service, data, blocking=True, context=context)
        except Exception as err:  # noqa: BLE001 - one bad device must not stop the rest
            _LOGGER.warning("%s.%s for %s failed: %s", domain, service, data.get("entity_id"), err)
            self._log(f"⚠️ {domain}.{service} {data.get('entity_id')} failed")
            return False
        return True

    def _log(self, text: str) -> None:
        self.activity.appendleft(f"{dt_util.now():%H:%M} {text}")

    # ----------------------------------------------------------- setup check

    def _name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return f"{state.name} ({entity_id})" if state else entity_id

    def setup_report(self) -> tuple[str, list[str]]:
        """('ok'|'warning'|'problem', report lines)."""
        lines: list[str] = []
        bad = warn = False

        def ok(text: str) -> None:
            lines.append(f"✅ {text}")

        def warning(text: str) -> None:
            nonlocal warn
            warn = True
            lines.append(f"⚠️ {text}")

        def problem(text: str) -> None:
            nonlocal bad
            bad = True
            lines.append(f"❌ {text}")

        when = f" since {dt_util.as_local(self.mode_changed):%a %H:%M}" if self.mode_changed else ""
        lines.append(f"**Mode:** {'🌙 Night' if self.mode is Mode.NIGHT else '☀️ Day'}{when}"
                     f"{f' ({self.mode_source})' if self.mode_source else ''}")
        back = " (back on at the next scheduled morning or night)" if any(self._times()) else ""
        if not self.enabled:
            warning(f"Automatic control is switched off{back}")
        if not self.motion_enabled:
            warning(f"Motion lights are switched off{back}")

        lines.append("**Lights that follow day/night**")
        styled = self.styled_lights
        if not styled:
            warning("No lights chosen yet (Configure → Lights, or add a motion zone)")
        caps = {"white": "tunable white", "color": "colour", "dim": "dimmable only", "onoff": "on/off only"}
        for light in styled:
            state = self.hass.states.get(light)
            if state is None:
                problem(f"{light} not found")
            elif state.state not in ("on", "off"):
                warning(f"{self._name(light)} is {state.state}")
            else:
                cap = light_capability(state.attributes.get("supported_color_modes"))
                ok(f"{self._name(light)}: {state.state}, {caps[cap]}")
        if never := sorted(self.never_touch):
            lines.append("**Never touched:** " + ", ".join(self._name(x) for x in never))

        lines.append("**Motion zones**")
        zones = self.zones()
        if not zones:
            warning("No motion zones yet (Add motion zone)")
        for sub in self.config_entry.subentries.values():
            if sub.subentry_type != SUBENTRY_ZONE:
                continue
            zone = self.zone(sub.subentry_id)
            if zone is None:
                continue
            ignored = [x for x in sub.data.get(CONF_LIGHTS) or [] if x in self.never_touch]
            if ignored:
                warning(f"{zone.name}: {', '.join(ignored)} is on the never-touch list and is skipped")
            for sensor in zone.sensors:
                st = self.hass.states.get(sensor)
                if st is None:
                    problem(f"{zone.name}: motion sensor {sensor} not found")
                elif st.state in ("unavailable", "unknown"):
                    warning(f"{zone.name}: {self._name(sensor)} is {st.state}")
                else:
                    ok(f"{zone.name}: {self._name(sensor)} reads {st.state}")
            if not zone.lights:
                warning(f"{zone.name}: no lights to turn on")
            else:
                when = {frozenset({Mode.NIGHT}): "at night", frozenset({Mode.DAY}): "in the day only (never at night)"}.get(
                    zone.modes, "day and night")
                ok(f"{zone.name}: turns on {len(zone.lights)} light(s) {when}, off {zone.off_minutes:g} min after the last motion")
            if zone.lux_sensor:
                st = self.hass.states.get(zone.lux_sensor)
                unit = f" {st.attributes.get('unit_of_measurement')}" if st and st.attributes.get("unit_of_measurement") else ""
                if st is None:
                    problem(f"{zone.name}: light sensor {zone.lux_sensor} not found")
                elif light_level(st.state) is None:
                    warning(f"{zone.name}: {self._name(zone.lux_sensor)} is {st.state}; "
                            "motion turns the lights on whatever the light level")
                else:
                    reading = light_level(st.state)
                    bright = "bright enough, motion leaves the lights off" if bright_enough(zone, reading) else "dark enough for motion lights"
                    ok(f"{zone.name}: {self._name(zone.lux_sensor)} reads {reading:g}{unit}; "
                       f"{bright} (level {zone.lux_level:g}{unit})")
            if lit := self.motion.zone_lights(zone.zone_id):
                until = self.motion.deadline.get(zone.zone_id)
                lines.append(f"  💡 on from motion: {', '.join(lit)}"
                             + (f" until {dt_util.as_local(until):%H:%M}" if until else ""))

        lines.append("**Voice**")
        night_p, morning_p = clean_phrases(self.opt(CONF_NIGHT_PHRASES)), clean_phrases(self.opt(CONF_MORNING_PHRASES))
        if self.voice_status == "listening":
            ok(f"Listening for {', '.join(repr(p) for p in night_p)} and {', '.join(repr(p) for p in morning_p)}")
        elif self.voice_status == "disabled":
            lines.append("➖ Voice commands are switched off")
        else:
            problem(f"Voice commands unavailable ({self.voice_error}). Is Assist set up?")

        lines.append("**Schedule**")
        night_at, morning_at = self._times()
        if night_at or morning_at:
            ok(f"Night at {night_at:%H:%M}" if night_at else "Night only by voice/button")
            ok(f"Morning at {morning_at:%H:%M}" if morning_at else "Morning only by voice/button")
            sched = self._schedule()
            if days_off := sched.get("days_off"):
                names = ", ".join(WEEKDAYS[d].title() for d in sorted(days_off))
                parts = []
                if night_at:
                    parts.append(f"night at {sched['weekend_night_at']:%H:%M} the evening before")
                if morning_at:
                    parts.append(f"morning at {sched['weekend_morning_at']:%H:%M}")
                ok(f"Days off ({names}): {' and '.join(parts)}")
            else:
                lines.append("➖ Same times every day (no weekend times)")
        else:
            lines.append("➖ No times set; switches only by voice or button")

        lines.append("**TV sleep timer**")
        tvs = self.opt(CONF_TVS) or []
        if not tvs:
            lines.append("➖ No TVs chosen")
        for tv in tvs:
            st = self.hass.states.get(tv)
            if st is None:
                problem(f"{tv} not found")
            else:
                ok(f"{self._name(tv)} is {st.state}")
        if tvs:
            if self.tv_deadline:
                lines.append(f"⏲️ TVs turn off at {dt_util.as_local(self.tv_deadline):%H:%M}")
            else:
                lines.append(f"➖ Timer not running ({float(self.opt(CONF_TV_MINUTES)):g} min after good night)")

        return ("problem" if bad else "warning" if warn else "ok"), lines

    async def async_run_setup_check(self) -> None:
        level, lines = self.setup_report()
        title = {"ok": "✅ Day & Night Lighting: all good",
                 "warning": "⚠️ Day & Night Lighting: check these",
                 "problem": "❌ Day & Night Lighting: problems found"}[level]
        persistent_notification.async_create(
            self.hass, "\n\n".join(lines), title=title, notification_id=f"{DOMAIN}_{self.config_entry.entry_id}_check"
        )
        self.async_update_listeners()

    def snapshot(self) -> dict[str, Any]:
        return {
            **self._export(),
            "enabled": self.enabled,
            "motion_enabled": self.motion_enabled,
            "voice_status": self.voice_status,
            "activity": list(self.activity),
        }
