"""Single source of truth for all 75 official ripped Clawd animations.

Maps untouched source keys in ripped_animations.json to canonical snake_case IDs,
accurate human-readable display names, gameplay roles, hero frames, and compact fallbacks.
"""

from __future__ import annotations

import datetime
import os
from dataclasses import dataclass
from typing import Dict, List, Optional


VALID_EVENTS = ("christmas",)


def active_seasonal_event(
    today: Optional[datetime.date] = None,
    override: Optional[str] = None,
) -> Optional[str]:
    """Return the active seasonal event name (e.g. 'christmas') or None.

    Precedence: explicit override -> CLAWD_PET_SEASON env var -> local calendar date.
    Christmas window runs Dec 15 through Jan 5 inclusive.
    """
    choice = override if override is not None else os.environ.get("CLAWD_PET_SEASON")
    if choice is not None:
        norm = choice.strip().lower()
        if norm in ("none", "off", "false", "0"):
            return None
        if norm in VALID_EVENTS:
            return norm
        # "auto" or unrecognized falls through to calendar date

    d = today if today is not None else datetime.date.today()
    if (d.month == 12 and d.day >= 15) or (d.month == 1 and d.day <= 5):
        return "christmas"
    return None


@dataclass(frozen=True)
class Anim:
    id: str                  # canonical snake_case ID
    label: str               # human-readable display name
    source: str              # exact key in ripped_animations.json (never modified)
    role: str                # ambient | reaction | care | game | lifecycle | sleep
    loops: int               # 0 = loop until replaced; N = one-shot N cycles
    fps: float               # playback rate
    compact: str             # compact-mode fallback sequence name in sprites.ANIMATIONS
    hero_frame: int          # representative frame for cowsay & previews
    flippable: bool = False  # render-time horizontal mirror allowed (JSON untouched)
    compact_prop: str = ""   # optional enclosure prop in compact mode (e.g. '⌨')
    event: str = ""          # optional seasonal event gate (e.g. 'christmas')
    loop_start: int = 0      # first HD frame to repeat after the initial pass
    # How the clip connects to a neutral Clawd, see transitions.py ("" = already lines up)
    enter: str = ""
    leave: str = ""


ANIM_LIST: List[Anim] = [
    Anim("sway",              "Swaying",           "Swaying",               "ambient",   0, 12.0, "idle",      18),
    Anim("glance",            "Glancing",          "LookingAroundEyesOnly", "ambient",   1, 12.0, "look",      14),
    Anim("look_around",       "Looking Around",    "LookingAround",         "ambient",   1, 12.0, "look",       0),
    Anim("walk",              "Walking",           "Walking",               "ambient",   2, 12.0, "waddle",    10, flippable=True),
    Anim("crab_walk",         "Crab Walk",         "CrabWalking",           "ambient",   2, 12.0, "waddle",     8),
    Anim("run",               "Running",           "Running",               "care",      2, 12.0, "waddle",     8, flippable=True),
    Anim("jump",              "Jumping",           "Jumping",               "care",      1, 12.0, "jump",      10),
    Anim("turn",              "Turning Around",    "Turning",               "game",      1, 12.0, "look",      12),
    Anim("point",             "Pointing",          "Pointing",              "reaction",  1, 12.0, "point",     21, flippable=True),
    Anim("excited",           "Excited",           "Excited",               "care",      2, 12.0, "celebrate", 10),
    Anim("jump_happy",        "Happy Jump",        "JumpingHappy",          "reaction",  1, 12.0, "celebrate", 10),
    Anim("dance_happy",       "Happy Dance",       "DancingHappy",          "reaction",  2, 12.0, "dance",     16),
    Anim("wave",              "Waving",            "Waving",                "reaction",  2, 12.0, "wave",       7),
    Anim("think",             "Thinking",          "Thinking",              "ambient",   1, 12.0, "think",     19),
    Anim("eureka",            "Eureka!",           "Lightbulb",             "reaction",  1, 12.0, "eureka",    27),
    Anim("desktop_work",      "Desktop Work",      "Desktop",               "care",      0, 12.0, "typing",    40, compact_prop="⌨"),
    Anim("laptop",            "Laptop Coding",     "Laptop",                "game",      0, 12.0, "typing",    20, compact_prop="⌨"),
    Anim("late_night_coding", "Late-Night Coding", "VSCodeLaptop",          "ambient",   0, 12.0, "typing",    20, compact_prop="⌨"),
    Anim("hula",              "Hula",              "Hula",                  "game",      0, 12.0, "dance",     19, enter="skirt", leave="skirt"),
    Anim("breakdance",        "Breakdance",        "BreakDancing",          "reaction",  1, 12.0, "dance",     74, enter="crouch", leave="crouch"),
    Anim("confetti",          "Confetti!",         "Confetti",              "lifecycle", 1, 12.0, "confetti",  15),
    Anim("sparkler",          "Sparkler",          "Spark",                 "lifecycle", 1, 12.0, "confetti",  33),
    Anim("disappointed",      "Disappointed",      "Disappointed",          "reaction",  1, 12.0, "sad",       22),
    Anim("facepalm",          "Facepalm",          "Facepalm",              "reaction",  1, 12.0, "facepalm",  17),
    Anim("dizzy",             "Dizzy",             "Dizzy",                 "reaction",  0, 12.0, "sick",      16),
    Anim("meditate",          "Meditating",        "Meditating",            "ambient",   0, 12.0, "meditate",  30),
    Anim("sleeping",          "Sleeping",          "VSCodeSleep",           "sleep",     0, 12.0, "sleep",     20, loop_start=10),
    Anim("waking_up",         "Waking Up",         "VSCodeWake",            "lifecycle", 1, 12.0, "wake",      30),
    Anim("lurking",           "Lurking",           "Lurking",               "ambient",   1, 12.0, "look",      30, flippable=True, enter="offstage", leave="offstage"),
    Anim("racing_car",        "Racing Car",        "RacingCar",             "ambient",   1, 12.0, "waddle",    24, flippable=True),
    Anim("reading",           "Reading",           "Book",                  "ambient",   1, 12.0, "think",     45),
    Anim("soccer",            "Soccer",            "Soccer",                "care",      1, 12.0, "dance",     50, flippable=True),
    Anim("coffee",            "Coffee Break",      "Coffee",                "reaction",  1, 12.0, "idle",      25),
    Anim("cooking",           "Cooking",           "Cooking",               "ambient",   2, 12.0, "typing",     8, enter="offstage", leave="offstage"),
    Anim("snowman",           "Snowman",           "Snowman",               "ambient",   1, 12.0, "celebrate", 35, flippable=True, event="christmas", enter="crouch", leave="sink"),
    Anim("ice_skating",       "Ice Skating",       "IceSkating",            "ambient",   1, 12.0, "dance",     15, flippable=True, event="christmas", enter="hat", leave="hat"),
    Anim("snowboarding",      "Snowboarding",      "Snowboarding",          "ambient",   1, 12.0, "dance",      9, flippable=True, event="christmas", enter="offstage", leave="offstage"),
    Anim("gift",              "Gift",              "Gift",                  "ambient",   1, 12.0, "celebrate", 33, flippable=True, event="christmas"),
    Anim("bell",              "Santa Bell",        "Bell",                  "ambient",   1, 12.0, "celebrate", 19, flippable=True, event="christmas", enter="hat", leave="hat"),
    Anim("cocoa",             "Hot Cocoa",         "Cocoa",                 "ambient",   1, 12.0, "idle",      41, flippable=True, event="christmas"),
    Anim("frozen",            "Frozen",            "Frozen",                "ambient",   1, 12.0, "sick",      37, event="christmas"),
    Anim("santa",             "Santa Hat",         "Santa",                 "ambient",   1, 12.0, "celebrate",  8, event="christmas", enter="hat", leave="hat"),
    Anim("shivering",         "Shivering",         "Shivering",             "ambient",   2, 12.0, "sick",       5, event="christmas"),
    Anim("sleigh",            "Sleigh Ride",       "Sleigh",                "ambient",   1, 12.0, "waddle",     6, flippable=True, event="christmas"),
    Anim("astronaut",         "Astronaut",         "Astronaut",             "ambient",   1, 12.0, "jump",      60, flippable=True),
    Anim("bike",              "Bike Ride",         "Bike",                  "ambient",   1, 12.0, "waddle",     9, flippable=True),
    Anim("climbing",          "Climbing",          "Climbing",              "ambient",   2, 12.0, "jump",       1, flippable=True, enter="crouch", leave="crouch"),
    Anim("dive",              "Snorkel Dive",      "Dive",                  "ambient",   1, 12.0, "waddle",    12, flippable=True, enter="hat", leave="hat"),
    Anim("flipping",          "Flipping",          "Flipping",              "reaction",  2, 12.0, "jump",       9, enter="crouch", leave="crouch"),
    Anim("hold_up",           "Hold Up",           "HoldUp",                "ambient",   1, 12.0, "wave",       7, flippable=True, enter="crouch", leave="crouch"),
    Anim("hot",               "Overheated",        "Hot",                   "ambient",   1, 12.0, "sleepy",    13),
    Anim("kite",              "Flying Kite",       "Kite",                  "ambient",   1, 12.0, "celebrate", 15, flippable=True),
    Anim("pool",              "Pool Float",        "Pool",                  "ambient",   1, 12.0, "idle",      10, enter="offstage", leave="offstage"),
    Anim("scooter",           "Scooter",           "Scooter",               "ambient",   1, 12.0, "waddle",    11, flippable=True),
    Anim("shades",            "Shades",            "Shades",                "ambient",   1, 12.0, "idle",       9),
    Anim("skateboard",        "Skateboard",        "Skateboard",            "ambient",   1, 12.0, "waddle",    39, flippable=True),
    Anim("stretching",        "Stretching",        "Stretching",            "ambient",   1, 12.0, "idle",      10),
    Anim("arcade",            "Arcade",            "Arcade",                "ambient",   1, 12.0, "typing",    14, flippable=True, enter="offstage", leave="offstage"),
    Anim("berry_picking",     "Berry Picking",     "BerryPicking",          "ambient",   1, 12.0, "idle",      68, flippable=True),
    Anim("blooming",          "Blooming",          "Blooming",              "ambient",   1, 12.0, "celebrate", 49),
    Anim("bubble",            "Blowing Bubbles",   "Bubble",                "ambient",   1, 12.0, "idle",      20, flippable=True),
    Anim("confetti_happy",    "Confetti Party",    "ConfettiHappy",         "reaction",  1, 12.0, "confetti",  14),
    Anim("dancing",           "Dancing",           "Dancing",               "ambient",   2, 12.0, "dance",      8),
    Anim("fishing",           "Fishing",           "Fishing",               "ambient",   1, 12.0, "idle",      68, flippable=True),
    Anim("headphones",        "Headphones",        "Headphones",            "ambient",   1, 12.0, "dance",     45),
    Anim("heart",             "Heart",             "Heart",                 "reaction",  1, 12.0, "celebrate", 13),
    Anim("hula_hoop",         "Hula Hoop",         "HulaHoop",              "ambient",   1, 12.0, "dance",     20),
    Anim("juggling",          "Juggling",          "Juggling",              "ambient",   1, 12.0, "dance",     25),
    Anim("notebook",          "Notebook",          "Notebook",              "ambient",   1, 12.0, "think",     12),
    Anim("phone",             "Phone Call",        "Phone",                 "ambient",   1, 12.0, "look",      43),
    Anim("rainbow",           "Rainbow",           "Rainbow",               "reaction",  1, 12.0, "celebrate", 22),
    Anim("rose",              "Rose",              "Rose",                  "reaction",  1, 12.0, "celebrate",  6, flippable=True),
    Anim("snooze",            "Snoozing",          "Snooze",                "ambient",   1, 12.0, "sleepy",    21, leave="crouch"),
    Anim("watch",             "Checking Watch",    "Watch",                 "ambient",   1, 12.0, "look",      53),
    Anim("watering",          "Watering Plants",   "Watering",              "ambient",   1, 12.0, "idle",      94, flippable=True),
]

ANIM_CATALOG: Dict[str, Anim] = {a.id: a for a in ANIM_LIST}
BY_SOURCE_KEY: Dict[str, Anim] = {a.source: a for a in ANIM_LIST}


def resolve_anim(key: str) -> Optional[Anim]:
    """Resolve either a canonical ID (e.g. 'eureka') or raw JSON source key (e.g. 'Lightbulb')."""
    if key in ANIM_CATALOG:
        return ANIM_CATALOG[key]
    return BY_SOURCE_KEY.get(key)
