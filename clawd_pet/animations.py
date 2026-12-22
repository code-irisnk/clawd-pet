"""Single source of truth for all 38 official ripped Clawd animations.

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
    Anim("hula",              "Hula",              "Hula",                  "game",      0, 12.0, "dance",     19),
    Anim("breakdance",        "Breakdance",        "BreakDancing",          "reaction",  1, 12.0, "dance",     74),
    Anim("confetti",          "Confetti!",         "Confetti",              "lifecycle", 1, 12.0, "confetti",  15),
    Anim("sparkler",          "Sparkler",          "Spark",                 "lifecycle", 1, 12.0, "confetti",  33),
    Anim("disappointed",      "Disappointed",      "Disappointed",          "reaction",  1, 12.0, "sad",       22),
    Anim("facepalm",          "Facepalm",          "Facepalm",              "reaction",  1, 12.0, "facepalm",  17),
    Anim("dizzy",             "Dizzy",             "Dizzy",                 "reaction",  0, 12.0, "sick",      16),
    Anim("meditate",          "Meditating",        "Meditating",            "ambient",   0, 12.0, "meditate",  30),
    Anim("sleeping",          "Sleeping",          "VSCodeSleep",           "sleep",     0, 12.0, "sleep",     20, loop_start=10),
    Anim("waking_up",         "Waking Up",         "VSCodeWake",            "lifecycle", 1, 12.0, "wake",      30),
    Anim("lurking",           "Lurking",           "Lurking",               "ambient",   1, 12.0, "look",      30, flippable=True),
    Anim("racing_car",        "Racing Car",        "RacingCar",             "ambient",   1, 12.0, "waddle",    24, flippable=True),
    Anim("reading",           "Reading",           "Book",                  "ambient",   1, 12.0, "think",     45),
    Anim("soccer",            "Soccer",            "Soccer",                "care",      1, 12.0, "dance",     50, flippable=True),
    Anim("coffee",            "Coffee Break",      "Coffee",                "reaction",  1, 12.0, "idle",      25),
    Anim("cooking",           "Cooking",           "Cooking",               "ambient",   2, 12.0, "typing",     8),
    Anim("snowman",           "Snowman",           "Snowman",               "ambient",   1, 12.0, "celebrate", 35, flippable=True, event="christmas"),
    Anim("ice_skating",       "Ice Skating",       "IceSkating",            "ambient",   1, 12.0, "dance",     15, flippable=True, event="christmas"),
    Anim("snowboarding",      "Snowboarding",      "Snowboarding",          "ambient",   1, 12.0, "dance",      9, flippable=True, event="christmas"),
    Anim("gift",              "Gift",              "Gift",                  "ambient",   1, 12.0, "celebrate", 33, flippable=True, event="christmas"),
]

ANIM_CATALOG: Dict[str, Anim] = {a.id: a for a in ANIM_LIST}
BY_SOURCE_KEY: Dict[str, Anim] = {a.source: a for a in ANIM_LIST}


def resolve_anim(key: str) -> Optional[Anim]:
    """Resolve either a canonical ID (e.g. 'eureka') or raw JSON source key (e.g. 'Lightbulb')."""
    if key in ANIM_CATALOG:
        return ANIM_CATALOG[key]
    return BY_SOURCE_KEY.get(key)
