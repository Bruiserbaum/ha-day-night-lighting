# Day & Night Lighting

![icon](custom_components/day_night_lighting/brand/icon.png)

A Home Assistant integration that runs the house's lights in two modes:

- **🌙 Night.** Lights go dim and warm, like candlelight, at a brightness you choose. Motion sensors light the way, and those lights switch themselves off again so nothing stays on all night. Bedrooms are never lit by motion at night, so nobody sleeping gets woken.
- **☀️ Day.** Lights go bright and white (on bulbs that can change white). Lights you switch on stay on until night.

Night starts when you say **"good night"** to Assist, press the button, or at a set time. Day starts when you say **"good morning"**. An hour after good night, any TV still on is switched off, like a sleep timer.

## Install

Home Assistant 2026.11 and newer:

1. **Settings → Marketplace → ⋮ → Add from link**
2. Paste `https://github.com/Bruiserbaum/ha-day-night-lighting`, type **Integration**
3. Download **Day & Night Lighting**, then restart Home Assistant
4. **Settings → Devices & services → Add integration → Day & Night Lighting**

Before 2026.11 use HACS the same way (*Custom repositories*). Manual: copy `custom_components/day_night_lighting` into your `config/custom_components/`.

### Updating

New versions are published as GitHub releases. They appear under **Settings → Updates** and in the Marketplace. Click **Update**, then restart. Your settings and zones are kept.

## Set up

Setup asks four short pages. Everything can be changed later under **Configure**.

| Page | What you choose |
|---|---|
| **Lights** | Lights that follow day and night; lights to **never touch** (main bedroom); whether to fix lights as they're switched on; fade time |
| **Night and day looks** | Night brightness (default 20 %) and warmth (2200 K); day brightness (100 %) and white (4000 K) |
| **Schedule and good night** | Optional night and morning times; optional **different times on days off** (weekends: a later night and a later morning); lights to turn **off** at good night (porch, downstairs…) |
| **Voice and TV sleep timer** | Voice on/off and the phrases; which TVs; timer length (60 min); whether a scheduled night also starts the timer |

Then add **motion zones** (**Add motion zone** on the integration page). Each zone has motion sensors, the lights they turn on, **when** motion turns them on, and how long until they switch off (default 45 min). For example:

| Zone | Motion sensors | Lights | When |
|---|---|---|---|
| First floor | Hallway, kitchen, stairs | Hall, kitchen under-cabinet, stair lights | Night only |
| Upstairs | Upstairs landing, guest bath | Landing, bath | Night only |
| Main bedroom | Bedroom motion | Bedroom ceiling, lamps | **Day only (bedroom)** |

**Bedrooms:** set a bedroom zone to **Day only**. Walking in during the day lights it up (and it switches off after the countdown), but at night motion never turns it on, so someone sleeping isn't woken by lights clicking on. If someone switches a bedroom light on at night by hand, it still comes on dim and warm.

**Light sensors:** each zone can also have a **light sensor** (any lux / illuminance sensor in that area) and a **Bright enough at** level (default 100 lx). If the room is already at least that bright when motion is seen, the lights stay off. This works day and night, so a sunny room or a light evening isn't lit for nothing. If the room gets dark while someone's still there (motion in the last countdown period), the lights come on then. If the sensor is unavailable, motion works as if there were no sensor. To pick a level, look at what the sensor reads on a bright day and on a dull one, and choose something in between.

**Never touch** is stricter: those lights are never turned on, off, dimmed or brightened, by anything, at any time.

## What happens

**Good night** (voice, button, or the night time):
1. Mode switches to Night.
2. Every followed light that's **on** fades to the night look. Lights that are off stay off.
3. Lights on your *turn off at good night* list are switched off.
4. The TV sleep timer starts (voice or button; the schedule only if you turned that on).

**During the night:**
- **Motion** in a zone set to *Night only* or *Day and night* turns on that zone's lights that are **off**, at the night look. They switch off 45 minutes after the **last** motion; new motion restarts the countdown. A sensor stuck on can't keep them on, because the countdown runs from the last change.
- Lights **someone else** switches on (a wall switch, the app) are pulled down to the night look. Lights you switch on by hand are never switched off by the motion timer, and if you switch a motion light off yourself it's forgotten.
- When the **TV timer** runs out, each TV that's still on is switched off. TVs already off are left alone.

**Good morning** (voice, button, or the morning time):
1. Mode switches to Day and the TV timer is cancelled.
2. Every followed light that's on goes to the day look (bright, white).
3. Lights turned on by night-only motion zones just stay on; nothing turns them off.

**Weekends (days off).** Turn on *Different times on days off* under **Configure → Schedule and good night**, pick the days off (Saturday and Sunday by default) and set a night time and a morning time for them. Mornings on a day off use the day-off morning time, and so does the night *before* a day off: with a Saturday–Sunday weekend, Friday and Saturday nights switch late, Saturday and Sunday mornings switch late, and Sunday night is back to the weekday time because Monday is a workday. Voice and the buttons work as always, so saying "good night" early still switches straight away.

**During the day** motion only works in zones set to *Day only* or *Day and night* (bedrooms, say). Those lights come on at the day look and switch off after their countdown. A light that comes back on still dim and warm from last night is brightened. A light switched on at any other brightness, for example by a scene, is left alone.

### Bulbs that can't do everything

| Bulb | Night | Day |
|---|---|---|
| Tunable white | warm white, dimmed | chosen white, bright |
| Colour only (RGB) | matching amber, dimmed | matching white, bright |
| Dimmable | dimmed | bright |
| On/off | on/off only | on/off only |

## Voice

Say **"good night"**, **"goodnight"** or **"night night"**, or **"good morning"**, to any Assist device: a voice satellite, the companion app, or the Assist chat. Change the phrases under **Configure → Voice and TV sleep timer**. Assist answers "Done".

This uses Home Assistant's own Assist (the **Conversation** integration, which is on by default). If Assist isn't set up, the buttons and schedule still work, and the setup check says voice is unavailable.

Using a different voice assistant (Alexa, Google)? Expose the **Good night** and **Good morning** buttons (or a script that presses them) to it.

Keep the **Automatic control** and **Motion lights** switches *out* of Google Home and Alexa. They are configuration switches, so area commands ("turn off the living room") skip them, but if a voice assistant lists them as devices, "turn off everything" or a bedtime routine can still switch them off. If that happens anyway, they come back on at the next scheduled morning or night, and the activity log says who turned them off.

## Entities

On the main device:

| Entity | |
|---|---|
| `select.<name>_mode` | Day / Night. Changing it restyles lights but doesn't start the TV timer. Attributes: who changed it, when, and recent activity |
| `button.<name>_good_night` / `_good_morning` | The same as saying it |
| `button.<name>_cancel_tv_sleep_timer` | Stops the TV timer |
| `sensor.<name>_tvs_turn_off_at` | When the TV timer runs out |
| `switch.<name>_automatic_control` | Off pauses the schedule, motion lights and restyling until the next scheduled morning or night, when it comes back on by itself (so does saying good morning / good night). Voice and buttons still work |
| `switch.<name>_motion_lights` | Off stops motion lights only, until the next scheduled morning or night |
| `number.<name>_night_brightness`, `_night_warmth`, `_day_brightness`, `_day_white`, `_tv_sleep_timer_length` | Change these live |
| `sensor.<name>_setup_check` + **Run setup check** button | See below |

On each motion zone's device: **Lights on from motion** (which lights, attributes list them) and **Lights off at** (when they switch off).

`examples/dashboard.yaml` has a ready-made dashboard card.

## Checking it works

Press **Run setup check** (on the main device, under Diagnostic). It posts a notification listing:

- the mode, and who or what set it
- every followed light: found? on/off? what it can do (tunable white, colour, dimmable, on/off)
- the never-touch list
- each zone's motion sensors (with their current state), its lights, its light sensor's reading and whether the room counts as bright, and anything lit by motion right now
- whether voice is listening, and for which phrases
- the schedule
- each TV's state and the TV timer

The **Setup check** sensor shows the same report all the time (All good / Check report / Problem).

## When things go wrong

| Situation | What happens |
|---|---|
| A light or sensor is missing or unavailable | It's skipped; everything else still works. Shown in the setup check |
| A zone's light sensor is unavailable | Motion lights work as if there were no sensor |
| A light doesn't respond | Each command times out after 20 s and is logged; the others still run |
| Home Assistant restarts | Mode, motion lights and the TV timer are saved. Overdue lights and TVs are switched off when it's back, and a scheduled switch missed while it was down is caught up |
| Assist isn't available | Voice is skipped; buttons and schedule work |

## Development

```bash
pip install -r requirements_test.txt
python -m pytest -q
```

All decisions are in `engine.py` (no Home Assistant imports). `coordinator.py` carries them out. `python tools/make_icon.py custom_components/day_night_lighting/brand` redraws the icon.
