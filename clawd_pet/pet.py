"""Feature-complete Tamagotchi state machine, v2 save schema, v1 migration, and offline simulation."""

from __future__ import annotations

import datetime
import json
import os
import random
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

DEFAULT_STATE_PATH = Path.home() / ".local/share/clawd-pet/state.json"

SCHEMA_VERSION = 2
MAX_OFFLINE_DAYS = 14
MAX_OFFLINE_SECONDS = MAX_OFFLINE_DAYS * 86400

# Stage definitions: (key, min_age_seconds, bed_hour, wake_hour, wake_min, weight_cap_tokens)
STAGES: List[Tuple[str, int, int, int, int, int]] = [
    ("hatchling", 0,          20, 8,  0, 10_000),
    ("junior",    1 * 86400,  21, 8,  0, 16_000),
    ("teen",      3 * 86400,  22, 7, 30, 24_000),
    ("adult",     6 * 86400,  23, 7,  0, 32_000),
    ("elder",     14 * 86400, 22, 7,  0, 28_000),
]
STAGE_MAP = {s[0]: s for s in STAGES}
HATCH_DURATION_S = 300  # 5 minutes as a sleeping seed before hatching

# Cooldowns (seconds)
COOLDOWNS: Dict[str, float] = {
    "feed": 2.0,
    "pet": 1.5,
    "clean": 3.0,
    "heal": 90.0,
    "scold": 5.0,
    "lights": 1.0,
    "shop": 2.0,
}

SHOP_ITEMS: Dict[str, Dict[str, Any]] = {
    "coffee": {
        "label": "Coffee",
        "cost": 10,
        "summary": "+25 NRG, +4 HAP",
        "event": "shop_coffee",
    },
    "soccer": {
        "label": "Soccer",
        "cost": 15,
        "summary": "+18 HAP, +4 BND, -1k ctx",
        "event": "shop_soccer",
    },
    "book": {
        "label": "Tech Book",
        "cost": 20,
        "summary": "+10 DSC, +6 HAP, +10 XP",
        "event": "shop_book",
    },
}

TRAIT_DESCRIPTIONS: Dict[str, str] = {
    "staff_engineer": "1.5x work pay, fewer fake calls",
    "vibe_coder": "1.5x game HAP, more playful",
    "night_owl": "+2h bedtime, no late-night drain",
    "rubber_duck": "25% slower happiness decay",
    "legacy_code": "slower HP regen (1/h)",
}

WORK_SHIFT_DURATION_S = 45.0
HOOK_EVENT_COOLDOWN_S = 60.0
HOOK_EVENTS = ("commit", "tests-pass", "tests-fail", "session-done")

IDLE_THOUGHTS = [
    "I wonder if you prefer tabs to spaces",
    "compiling good vibes...",
    "0 warnings, 0 errors",
    "context window feels cozy",
    "grep -rn 'snacks' .",
    "watching the cursor blink",
    "ready to pair!",
    "pkill accidentally matched its own shell again",
    "refactoring my nap schedule",
    "thinking in unicode blocks",
    "git blame says it was you",
    "one more commit, then nap",
    "is it a bug if it's cute?",
    "rebasing my thoughts",
    "unnecessary tests are my love language",
    "listening to the fans spin",
    "compacting...",
    "npm install patience",
    "TODO: do nothing, beautifully",
    "my tokens are spent wisely",
    "sudo make me a snack",
]

CHRISTMAS_THOUGHTS = [
    "building a snowman in the terminal...",
    "lacing up my ice skates!",
    "let it snow, let it compile",
    "hot cocoa and warm CPUs",
    "checking the naughty/nice git log",
    "decking the enclosure with unicode blocks",
    "freezing my dependencies for winter",
]

RECOVER_THOUGHTS = [
    "recovered from a crash!",
    "back online! uptime: 0s and counting.",
    "rebooted. all services green!",
]

CURED_THOUGHTS = [
    "yuck… hotfix worked! all better!",
    "patch applied. feeling stable!",
    "bug squashed! (the medicine tasted awful)",
]

UNNEEDED_MEDS_THOUGHTS = [
    "yuck! I wasn't even sick!",
    "why am I taking meds? I'm fine!",
    "ewww!! and for what?",
    "that was a false alarm, doc!",
]

PET_THOUGHTS = [
    "happy crab noises <3",
    "head pats: +1 morale",
    "this is the best part of my uptime",
    "*clicks claws happily*",
]

PET_CAPPED_THOUGHTS = [
    "purring happily!",
    "crab warm and fuzzy",
    "thank you! <3",
    "still nice, just a lot of pats today",
]

CLEAN_THOUGHTS = [
    "squeaky clean.",
    "rm -rf mess. much better.",
    "my sandbox is spotless now!",
    "fresh enclosure, fresh mind!",
]

SPOTLESS_THOUGHTS = [
    "already spotless, extra shine!",
    "nothing to clean, but thanks!",
]

SCOLD_RIGHT_THOUGHTS = [
    "okay, okay… back to focus.",
    "fair. I'll stop pinging you.",
    "noted. no more fake alerts.",
    "can't a clawd be needy?",
]

SCOLD_WRONG_THOUGHTS = [
    "ouch… what did I do?!",
    "I didn't do anything wrong!",
    "that was uncalled for…",
]

MEAL_THOUGHTS = [
    "nom nom! hearty meal",
    "fully loaded. best prompt ever.",
    "that hit the spot. 200 OK.",
]

SNACK_THOUGHTS = [
    "mmm, sweet token snack!",
    "crunchy tokens. 10/10.",
    "snack acquired. morale +1.",
]

FULL_THOUGHTS = [
    "I'm full! (context bloated)",
    "no more, my buffer is full!",
    "can't fit another token!",
]

NAP_DONE_THOUGHTS = [
    "nice power nap!",
    "refreshed! cache cleared.",
    "woke up with zero merge conflicts.",
]

WORK_START_THOUGHTS = [
    "clocked in! shipping features (45s)…",
    "opening the editor. let's ship it (45s)…",
    "coffee compiled. starting shift (45s)…",
]

DREAM_THOUGHTS = [
    "zZz… dreaming in unicode",
    "zZz… dreaming of green CI",
    "zZz… chasing a segfault",
    "zZz… counting sheep(), returned None",
]

EXERCISE_THOUGHTS = [
    "pruned -2k context! feeling nimble!",
    "garbage collected! lighter already.",
    "trimmed the context window. brisk!",
]

ROMAN_NUMERALS = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _roman(n: int) -> str:
    if 1 <= n < len(ROMAN_NUMERALS):
        return ROMAN_NUMERALS[n]
    return str(n)


def _local_dt(ts: float) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(ts)


@dataclass
class OfflineSummary:
    away_seconds: float
    slept_seconds: float = 0.0
    messes_added: int = 0
    evolved_to: Optional[str] = None
    got_sick: bool = False
    critical_on_return: bool = False
    long_absence: bool = False

    def format_line(self) -> str:
        hrs = int(self.away_seconds // 3600)
        mins = int((self.away_seconds % 3600) // 60)
        away_str = f"{hrs}h {mins}m" if hrs else f"{mins}m"
        bits: List[str] = []
        if self.slept_seconds >= 600:
            sh = int(self.slept_seconds // 3600)
            sm = int((self.slept_seconds % 3600) // 60)
            bits.append(f"slept {sh}h {sm}m" if sh else f"slept {sm}m")
        if self.messes_added:
            bits.append(f"made {self.messes_added} mess{'es' if self.messes_added > 1 else ''}")
        if self.evolved_to:
            bits.append(f"evolved to {self.evolved_to.title()}!")
        if self.got_sick:
            bits.append("caught a bug")
        if self.critical_on_return:
            bits.append("needs urgent medicine!")
        if not bits:
            bits.append("kept things tidy")
        return f"Away {away_str}: {', '.join(bits)}."


@dataclass
class PetState:
    schema_version: int = SCHEMA_VERSION
    name: str = "Clawd"
    generation: int = 1
    born_at: float = field(default_factory=time.time)
    last_tick: float = field(default_factory=time.time)
    age_paused_s: float = 0.0

    hatched: bool = True
    stage: str = "hatchling"
    title: str = "Seed"
    traits: List[str] = field(default_factory=list)

    # Core stats (0..100, 100 = good)
    hunger: float = 82.0        # Fullness (satiety)
    happiness: float = 82.0
    energy: float = 88.0
    hygiene: float = 92.0
    health: float = 100.0
    discipline: float = 25.0
    bond: float = 35.0

    weight_tokens: int = 5_000  # Context weight in tokens
    credits: int = 15
    xp: int = 0

    messes: int = 0
    asleep: bool = False
    lights_off: bool = False
    nap_until: Optional[float] = None
    lights_on_sleep_since: Optional[float] = None
    late_night_logged_day: Optional[str] = None
    next_mess_at: Optional[float] = None

    sick: bool = False
    sick_since: Optional[float] = None
    doses_given: int = 0
    critical_since: Optional[float] = None
    critical_window_s: float = 1800.0  # 30m live, 2h if returned critical from offline
    deprecated: bool = False

    care_mistakes: int = 0
    late_nights: int = 0
    happiness_samples: int = 1
    happiness_sum: float = 82.0

    # Pending attention call: {"kind": "hunger|happiness|sick|lights|mess|fake", "fake": bool, "since": float, "mistake_counted": bool}
    pending_call: Optional[Dict[str, Any]] = None
    last_fake_roll: float = field(default_factory=time.time)
    last_sick_roll: float = field(default_factory=time.time)

    # Sitter / Pause mode
    sitter_active: bool = False
    sitter_since: Optional[float] = None

    # Active work shift end timestamp
    work_until: Optional[float] = None
    work_eureka_fired: bool = False

    # Cooldowns & anti-mash tracking (persisted epoch timestamps)
    cooldowns: Dict[str, float] = field(default_factory=dict)
    pet_timestamps: List[float] = field(default_factory=list)  # for 5/h bond cap
    refusal_streak: int = 0

    thought: str = "hello, terminal!"
    pending_reaction: Optional[str] = None
    journal: List[Dict[str, Any]] = field(default_factory=list)
    hall_of_fame: List[Dict[str, Any]] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=lambda: {"mode": "hd", "bell": False})
    extra_fields: Dict[str, Any] = field(default_factory=dict)

    # Runtime-only (not persisted)
    queued_events: List[str] = field(default_factory=list, repr=False)
    last_offline_summary: Optional[OfflineSummary] = field(default=None, repr=False)
    _sim_accumulator: float = field(default=0.0, repr=False)

    @property
    def age_seconds(self) -> float:
        now = time.time()
        paused = self.age_paused_s
        if self.sitter_active and self.sitter_since is not None:
            paused += max(0.0, now - self.sitter_since)
        return max(0.0, (now - self.born_at) - paused)

    @property
    def stage_info(self) -> Tuple[str, int, int, int, int, int]:
        return STAGE_MAP.get(self.stage, STAGES[0])

    @property
    def weight_cap(self) -> int:
        return self.stage_info[5]

    @property
    def context_overflow(self) -> bool:
        return self.weight_tokens > self.weight_cap

    @property
    def xp_level(self) -> int:
        return 1 + max(0, self.xp) // 50

    @property
    def xp_to_next_level(self) -> int:
        return 50 - (max(0, self.xp) % 50)

    def trait_summary(self) -> str:
        if not self.traits:
            return "none yet (unlocks at Adult)"
        return "; ".join(TRAIT_DESCRIPTIONS.get(t, t) for t in self.traits)

    @property
    def happiness_avg(self) -> float:
        return self.happiness_sum / max(1, self.happiness_samples)

    @property
    def is_working(self) -> bool:
        return self.work_until is not None and time.time() < self.work_until

    @property
    def is_critical(self) -> bool:
        return self.critical_since is not None and not self.deprecated

    @property
    def mood(self) -> str:
        if self.deprecated:
            return "Deprecated"
        if self.sitter_active:
            return "Sitter"
        if self.is_critical:
            return "Critical"
        if self.sick:
            return "Sick"
        if self.asleep:
            return "Sleeping"
        if self.energy < 30:
            return "Tired"
        if self.hunger < 30 or self.hygiene < 30:
            return "Grumpy"
        if self.happiness < 50:
            return "Bored"
        if self.happiness >= 85 and self.energy >= 60:
            return "Ecstatic"
        return "Content"

    def log(self, text: str, ts: Optional[float] = None) -> None:
        t = time.time() if ts is None else ts
        self.journal.append({"t": round(t, 1), "msg": text})
        if len(self.journal) > 50:
            self.journal = self.journal[-50:]

    def schedule_window(self, ts: float) -> Tuple[bool, bool]:
        """Return (is_bedtime_now, is_drowsy_now) based on local wall clock and stage."""
        dt = _local_dt(ts)
        _, _, bed_h, wake_h, wake_m, _ = self.stage_info
        if "night_owl" in self.traits:
            bed_h = (bed_h + 2) % 24
        now_min = dt.hour * 60 + dt.minute
        bed_min = bed_h * 60
        wake_min = wake_h * 60 + wake_m

        if bed_min > wake_min:
            in_bed = now_min >= bed_min or now_min < wake_min
        else:
            in_bed = bed_min <= now_min < wake_min

        drowsy_start = (bed_min - 20) % 1440
        if drowsy_start < bed_min:
            drowsy = drowsy_start <= now_min < bed_min
        else:
            drowsy = now_min >= drowsy_start or now_min < bed_min
        return in_bed, drowsy

    def cooldown_remaining(self, action: str, now: Optional[float] = None) -> float:
        t = time.time() if now is None else now
        until = self.cooldowns.get(action, 0.0)
        return max(0.0, until - t)

    def _set_cooldown(self, action: str, duration: Optional[float] = None, now: Optional[float] = None) -> None:
        t = time.time() if now is None else now
        dur = COOLDOWNS.get(action, 0.0) if duration is None else duration
        if dur > 0:
            self.cooldowns[action] = t + dur

    def _clear_call_if(self, *kinds: str) -> bool:
        if self.pending_call and self.pending_call.get("kind") in kinds:
            if not self.pending_call.get("fake"):
                self.bond = _clamp(self.bond + 2)
            self.pending_call = None
            return True
        return False

    def _raise_call(self, kind: str, fake: bool, ts: float) -> None:
        if self.pending_call is not None:
            return
        self.pending_call = {
            "kind": kind,
            "fake": fake,
            "since": ts,
            "mistake_counted": False,
        }

    def _check_evolution(self, ts: float, offline: bool = False) -> Optional[str]:
        age = max(0.0, (ts - self.born_at) - self.age_paused_s)

        # Hatchling egg/seed hatches after 5 minutes
        if not self.hatched and age >= HATCH_DURATION_S:
            self.hatched = True
            self.asleep = False
            self.title = "Hatchling"
            self.log("Hatched into the terminal!", ts)
            self.queued_events.append("hatch")

        # Determine target stage from age
        target_stage = "hatchling"
        for s_key, min_age, *_ in STAGES:
            if age >= min_age:
                target_stage = s_key

        if target_stage == self.stage:
            return None

        old_stage = self.stage
        self.stage = target_stage
        care_score = self.bond + self.discipline - 8 * self.care_mistakes

        if target_stage == "junior":
            self.title = "Junior"
        elif target_stage == "teen":
            if care_score >= 120:
                self.title = "Junior Dev"
            elif care_score >= 60:
                self.title = "Intern"
            else:
                self.title = "Script Kiddie"
        elif target_stage == "adult":
            self.traits = []
            if self.discipline >= 70 and self.care_mistakes <= 2:
                self.title = "Staff Engineer"
                self.traits.append("staff_engineer")
            elif self.happiness_avg >= 70 and self.discipline < 50:
                self.title = "Vibe Coder"
                self.traits.append("vibe_coder")
            elif self.late_nights >= 4:
                self.title = "Night Owl"
                self.traits.append("night_owl")
            elif self.care_mistakes <= 5:
                self.title = "Rubber Duck"
                self.traits.append("rubber_duck")
            else:
                self.title = "Legacy Code"
                self.traits.append("legacy_code")
        elif target_stage == "elder":
            if not self.title.startswith("Emeritus "):
                base = self.title if self.title not in ("Seed", "Hatchling", "Junior") else "Rubber Duck"
                self.title = f"Emeritus {base}"

        self.log(f"Evolved: {old_stage.title()} -> {target_stage.title()} ({self.title})", ts)
        self.thought = f"evolved into {self.title}!"
        self.queued_events.append("evolve")
        return target_stage

    def step_minute(
        self,
        ts: float,
        rng: random.Random,
        offline: bool = False,
        offline_elapsed_s: float = 0.0,
        offline_mistakes_budget: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """Advance simulation by exactly 1 minute (60s)."""
        info: Dict[str, Any] = {"slept": False, "mess_added": False, "got_sick": False, "evolved": None}
        if self.deprecated:
            return info
        if self.sitter_active:
            if not offline:
                # Sitter drains bond gently (-1/h down to floor 30) so it can't be abused forever
                if self.bond > 30.0:
                    self.bond = max(30.0, self.bond - (1.0 / 60.0))
            return info

        dt_h = 1.0 / 60.0
        decay_mult = 0.5 if offline else 1.0
        stat_floor = 10.0 if (offline and offline_elapsed_s <= 12 * 3600) else 0.0

        # Active work shift completion
        if self.work_until is not None and ts >= self.work_until:
            self._finish_work_shift(ts, rng)

        # Circadian sleep & nap schedule
        in_bed, _ = self.schedule_window(ts)
        if not self.hatched:
            self.asleep = True
        elif self.asleep:
            if self.nap_until is not None:
                if ts >= self.nap_until:
                    self.asleep = False
                    self.nap_until = None
                    self.lights_off = False
                    self.lights_on_sleep_since = None
                    self.thought = random.choice(NAP_DONE_THOUGHTS)
                    self.log("Woke up from a nap", ts)
                    if not offline:
                        self.queued_events.append("wake")
            elif not in_bed:
                self.asleep = False
                self.lights_off = False
                self.lights_on_sleep_since = None
                self.thought = "good morning! git status?"
                self.log("Woke up for the morning", ts)
                if not offline:
                    self.queued_events.append("wake")
        else:
            if in_bed:
                if offline:
                    self.asleep = True
                    self.lights_off = True
                elif self.lights_off or self.energy <= 30.0:
                    self.asleep = True
                    self.lights_on_sleep_since = None if self.lights_off else ts
                    if not self.lights_off:
                        self._raise_call("lights", fake=False, ts=ts)
                        self.thought = "bedtime... lights please!"
                else:
                    # Lights left on past bedtime with energy > 30 -> late-night coding
                    day_key = _local_dt(ts).strftime("%Y-%m-%d")
                    if self.late_night_logged_day != day_key:
                        self.late_night_logged_day = day_key
                        self.late_nights += 1
                        self.log("Stayed up late coding with lights on", ts)
                    if self.pending_call is None:
                        self._raise_call("lights", fake=False, ts=ts)

        # Stat decay / recovery
        if self.asleep:
            info["slept"] = True
            self.hunger = max(stat_floor, _clamp(self.hunger - 3.0 * dt_h * decay_mult))
            self.happiness = max(stat_floor, _clamp(self.happiness - 1.0 * dt_h * decay_mult))
            self.hygiene = max(stat_floor, _clamp(self.hygiene - 1.0 * dt_h * decay_mult))
            e_gain = 15.0 * dt_h
            if not offline and not self.lights_off:
                e_gain *= 0.5
                if self.lights_on_sleep_since is None:
                    self.lights_on_sleep_since = ts
                elif ts - self.lights_on_sleep_since >= 900:
                    self._raise_call("lights", fake=False, ts=ts)
            self.energy = _clamp(self.energy + e_gain)
        else:
            self.hunger = max(stat_floor, _clamp(self.hunger - 8.0 * dt_h * decay_mult))
            hap_rate = 6.0 * (0.75 if "rubber_duck" in self.traits else 1.0)
            self.happiness = max(stat_floor, _clamp(self.happiness - hap_rate * dt_h * decay_mult))

            late_coding = in_bed and not self.lights_off and self.energy > 30.0
            e_rate = 10.0 if (late_coding and "night_owl" not in self.traits) else 5.0
            self.energy = max(stat_floor, _clamp(self.energy - e_rate * dt_h * decay_mult))

            hyg_rate = 4.0 + 5.0 * self.messes
            self.hygiene = max(stat_floor, _clamp(self.hygiene - hyg_rate * dt_h * decay_mult))

            # Scheduled mess after meals (~2-3h)
            if self.next_mess_at is not None and ts >= self.next_mess_at:
                self.next_mess_at = None
                if self.messes < 4:
                    self.messes += 1
                    info["mess_added"] = True
                    self.log("Left a stray bug in the enclosure", ts)

            # Bond drains gently only while neglected
            neglected = self.hunger < 20 or self.hygiene < 20 or self.sick or self.messes >= 3
            if neglected:
                self.bond = _clamp(self.bond - 1.0 * dt_h * decay_mult)

        # Track running happiness average
        self.happiness_samples += 1
        self.happiness_sum += self.happiness

        # Health model
        h_delta = 0.0
        if self.hunger < 20 or self.hygiene < 20 or self.messes >= 3:
            h_delta -= 5.0 * dt_h
        if self.sick:
            h_delta -= 6.0 * dt_h
        if h_delta == 0.0:
            regen = 1.0 if "legacy_code" in self.traits else 2.0
            h_delta += regen * dt_h

        new_health = _clamp(self.health + h_delta)
        if offline:
            new_health = max(1.0, new_health)
        self.health = new_health

        # Critical care & deprecation (never dies offline)
        if not offline:
            if self.health <= 0.0 and self.critical_since is None:
                self.critical_since = ts
                self.critical_window_s = 1800.0
                self.doses_given = 0
                self.log("Entered CRITICAL state!", ts)
                self.thought = "CRITICAL! Needs 3 meds + food!"
            elif self.critical_since is not None:
                if ts - self.critical_since >= self.critical_window_s:
                    self._deprecate(ts)

        # Hourly sickness roll
        if ts - self.last_sick_roll >= 3600.0:
            self.last_sick_roll = ts
            if not self.sick and self.hatched:
                prob = 0.0
                if self.hygiene < 30 or self.messes >= 2 or self.context_overflow:
                    prob += 0.15
                if in_bed and not self.asleep and not offline:
                    prob += 0.10
                if prob > 0 and rng.random() < prob:
                    self.sick = True
                    self.sick_since = ts
                    self.doses_given = 0
                    info["got_sick"] = True
                    self.log("Caught a bug (sick)", ts)

        # Attention calls & care mistakes
        if not offline and not self.deprecated and self.hatched:
            if self.pending_call is not None:
                elapsed_call = ts - float(self.pending_call["since"])
                if self.pending_call.get("fake"):
                    if elapsed_call >= 600.0:  # 10 min -> gives up
                        self.pending_call = None
                        self.thought = "nvm, I'll figure it out..."
                        self.queued_events.append("fake_call_expired")
                else:
                    if elapsed_call >= 900.0 and not self.pending_call.get("mistake_counted"):
                        self.pending_call["mistake_counted"] = True
                        self.care_mistakes += 1
                        self.log(f"Care mistake: unanswered {self.pending_call['kind']} call", ts)
            else:
                if self.sick:
                    self._raise_call("sick", fake=False, ts=ts)
                elif self.hunger <= 20:
                    self._raise_call("hunger", fake=False, ts=ts)
                elif self.happiness <= 20:
                    self._raise_call("happiness", fake=False, ts=ts)
                elif self.messes >= 2:
                    self._raise_call("mess", fake=False, ts=ts)
                elif not self.asleep and ts - self.last_fake_roll >= 3600.0:
                    self.last_fake_roll = ts
                    if min(self.hunger, self.happiness, self.energy, self.hygiene) > 40:
                        prob = 0.35 * (1.0 - self.discipline / 100.0)
                        if "staff_engineer" in self.traits:
                            prob *= 0.5
                        if "vibe_coder" in self.traits:
                            prob *= 1.5
                        if rng.random() < prob:
                            self._raise_call("fake", fake=True, ts=ts)
                            self.thought = "hey! hey! look at me!"
        elif offline and offline_mistakes_budget is not None:
            # At most 1 care mistake per 8h away when neglected
            if (self.hunger <= 15 or self.messes >= 3 or self.sick) and offline_mistakes_budget[0] > 0:
                if int(offline_elapsed_s) % (8 * 3600) < 60 and offline_elapsed_s >= 3600:
                    self.care_mistakes += 1
                    offline_mistakes_budget[0] -= 1

        ev = self._check_evolution(ts, offline=offline)
        if ev:
            info["evolved"] = ev

        return info

    def tick(self, now: Optional[float] = None) -> None:
        """Real-time tick called from the TUI loop (advances sim in clean 1-minute increments)."""
        t = time.time() if now is None else now
        if t < self.last_tick:
            self.last_tick = t
            return

        dt = t - self.last_tick
        self.last_tick = t

        if self.sitter_active:
            # Track bond decay gently in live sitter mode
            self._sim_accumulator += dt
            while self._sim_accumulator >= 60.0:
                self._sim_accumulator -= 60.0
                if self.bond > 30.0:
                    self.bond = max(30.0, self.bond - (1.0 / 60.0))
            return

        # Complete work shift promptly on exact second boundary
        if self.work_until is not None and t >= self.work_until:
            self._finish_work_shift(t, random.Random())

        self._sim_accumulator += dt
        rng = random.Random()
        while self._sim_accumulator >= 60.0:
            self._sim_accumulator -= 60.0
            self.step_minute(t - self._sim_accumulator, rng, offline=False)

    def simulate_offline(self, now: Optional[float] = None) -> Optional[OfflineSummary]:
        """Deterministic 1-minute offline catch-up from last_tick to now."""
        t = time.time() if now is None else now
        if t < self.last_tick:
            self.last_tick = t
            return None

        gap = t - self.last_tick
        if gap < 120.0:
            self.tick(t)
            return None

        if self.sitter_active:
            if self.sitter_since is None:
                self.sitter_since = self.last_tick
            self.last_tick = t
            return None

        long_absence = gap > MAX_OFFLINE_SECONDS
        sim_gap = min(gap, MAX_OFFLINE_SECONDS)
        if long_absence:
            self.log("Long absence (capped catch-up at 14 days)", t)

        steps = int(sim_gap // 60)
        seed = int(self.born_at * 1000) ^ int(self.last_tick * 1000)
        rng = random.Random(seed)
        summary = OfflineSummary(away_seconds=gap, long_absence=long_absence)
        mistakes_budget = [max(1, int(sim_gap // (8 * 3600)))]

        base_ts = self.last_tick
        for i in range(1, steps + 1):
            step_ts = base_ts + i * 60.0
            res = self.step_minute(
                step_ts,
                rng,
                offline=True,
                offline_elapsed_s=i * 60.0,
                offline_mistakes_budget=mistakes_budget,
            )
            if res["slept"]:
                summary.slept_seconds += 60.0
            if res["mess_added"]:
                summary.messes_added += 1
            if res["got_sick"]:
                summary.got_sick = True
            if res["evolved"]:
                summary.evolved_to = res["evolved"]

        self.last_tick = t

        # Enter critical care with a generous 2h window if returning with <=10 HP
        if self.health <= 10.0 and not self.deprecated:
            self.critical_since = t
            self.critical_window_s = 7200.0
            self.doses_given = 0
            summary.critical_on_return = True
            self.log("Returned in CRITICAL state (2h rescue window)", t)

        self.last_offline_summary = summary
        return summary

    def _finish_work_shift(self, ts: float, rng: random.Random) -> None:
        self.work_until = None
        pay = rng.randint(10, 25) + min(10, max(0, self.xp_level - 1))
        if "staff_engineer" in self.traits:
            pay = int(round(pay * 1.5))
        bonus = False
        if rng.random() < 0.10:
            pay += 10
            bonus = True
        self.credits += pay
        self.discipline = _clamp(self.discipline + 2)
        self.energy = _clamp(self.energy - 12)
        self.hunger = _clamp(self.hunger - 8)
        self.xp += 10
        if bonus:
            self.thought = f"eureka! shipped shift (+¢{pay} bonus!)"
            self.log(f"Work shift eureka bonus (+¢{pay})", ts)
            self.queued_events.append("work_eureka")
        else:
            self.thought = f"shift complete! earned ¢{pay}."
            self.log(f"Finished work shift (+¢{pay})", ts)
            self.queued_events.append("work_done")

    def _deprecate(self, ts: float) -> None:
        self.deprecated = True
        self.asleep = True
        self.lights_off = True
        self.pending_call = None
        entry = {
            "name": self.name,
            "generation": self.generation,
            "stage": self.stage,
            "title": self.title,
            "age_s": round(self.age_seconds),
            "credits": self.credits,
            "xp": self.xp,
            "deprecated_at": round(ts),
        }
        self.hall_of_fame.append(entry)
        self.log(f"{self.name} v{self.generation} gracefully deprecated.", ts)

    def start_new_generation(self, new_name: Optional[str] = None) -> str:
        now = time.time()
        next_gen = self.generation + 1
        base_name = self.name.split(" ")[0]
        gen_name = new_name or f"{base_name} {_roman(next_gen)}"
        carry_bond = round(self.bond * 0.10, 1)
        hof = list(self.hall_of_fame)
        settings = dict(self.settings)

        fresh = PetState(
            name=gen_name,
            generation=next_gen,
            born_at=now,
            last_tick=now,
            hatched=False,
            stage="hatchling",
            title="Seed",
            asleep=True,
            bond=_clamp(30.0 + carry_bond),
            hall_of_fame=hof,
            settings=settings,
            thought=f"Clawd v{next_gen} seed is warming up...",
        )
        fresh.log(f"New generation started: {gen_name} (bond carry +{carry_bond:.0f})", now)
        self.__dict__.update(fresh.__dict__)
        return "hatch"

    # ── Care Actions (return event names for BehaviorEngine) ─────────────

    def _handle_spoiled_fake_call(self) -> None:
        if self.pending_call and self.pending_call.get("fake"):
            self.discipline = _clamp(self.discipline - 5)
            self.pending_call = None
            self.log("Spoiled during a fake call (-5 discipline)")

    def _try_critical_recovery(self) -> bool:
        if self.is_critical and self.doses_given >= 3 and self.hunger > 20:
            self.critical_since = None
            self.sick = False
            self.sick_since = None
            self.doses_given = 0
            self.health = 35.0
            self.care_mistakes += 2
            self._clear_call_if("sick")
            self.thought = random.choice(RECOVER_THOUGHTS)
            self.log("Recovered from a crash (Critical Care)")
            return True
        return False

    def feed_meal(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            return None, "Busy finishing a work shift!"
        rem = self.cooldown_remaining("feed", now)
        if rem > 0:
            return None, f"Still chewing… ({rem:.1f}s)"

        if self.hunger >= 95:
            self.refusal_streak += 1
            self.weight_tokens += 1_000
            self._set_cooldown("feed", 10.0, now)
            if self.refusal_streak >= 3:
                self.refusal_streak = 0
                self.thought = "Clawd is ignoring you."
                return "ignored", self.thought
            self.thought = random.choice(FULL_THOUGHTS)
            return "meal_refused", self.thought

        self.refusal_streak = 0
        self._handle_spoiled_fake_call()
        self.hunger = _clamp(self.hunger + 30)
        self.weight_tokens += 1_000
        self.xp += 4
        self._clear_call_if("hunger")
        self._set_cooldown("feed", None, now)
        if self.next_mess_at is None:
            self.next_mess_at = now + random.uniform(2 * 3600, 3 * 3600)
        self.log("Ate a hearty meal (+1k ctx)")
        if self._try_critical_recovery():
            return "wake", self.thought
        self.thought = f"{random.choice(MEAL_THOUGHTS)} (+30 FUL)"
        return "meal", self.thought

    def feed_snack(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            return None, "Busy finishing a work shift!"
        rem = self.cooldown_remaining("feed", now)
        if rem > 0:
            return None, f"Still chewing… ({rem:.1f}s)"
        if self.credits < 5:
            self.thought = "need ¢5 for a snack — try [W]ork!"
            return "meal_refused", self.thought

        if self.hunger >= 95:
            self.refusal_streak += 1
            self.weight_tokens += 2_000
            self._set_cooldown("feed", 10.0, now)
            if self.refusal_streak >= 3:
                self.refusal_streak = 0
                self.thought = "Clawd is ignoring you."
                return "ignored", self.thought
            self.thought = "too stuffed for snacks!"
            return "meal_refused", self.thought

        self.refusal_streak = 0
        self._handle_spoiled_fake_call()
        self.credits -= 5
        self.hunger = _clamp(self.hunger + 10)
        self.happiness = _clamp(self.happiness + 12)
        self.weight_tokens += 2_000
        self.xp += 3
        self._clear_call_if("hunger", "happiness")
        self._set_cooldown("feed", None, now)
        self.log("Ate a snack (-¢5, +2k ctx)")
        if self._try_critical_recovery():
            return "wake", self.thought
        self.thought = f"{random.choice(SNACK_THOUGHTS)} (-¢5)"
        return "snack", self.thought

    def pet_clawd(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            return None, "Don't distract Clawd mid-shift!"
        rem = self.cooldown_remaining("pet", now)
        if rem > 0:
            return None, f"Easy there… ({rem:.1f}s)"

        self.refusal_streak = 0
        self._handle_spoiled_fake_call()
        self._set_cooldown("pet", None, now)

        # Max 5 bond grants per rolling hour
        self.pet_timestamps = [t for t in self.pet_timestamps if now - t < 3600.0]
        if len(self.pet_timestamps) < 5:
            self.pet_timestamps.append(now)
            self.bond = _clamp(self.bond + 4)
            self.happiness = _clamp(self.happiness + 6)
            self.xp += 2
            self._clear_call_if("happiness")
            self.thought = random.choice(PET_THOUGHTS)
        else:
            self.happiness = _clamp(self.happiness + 2)
            self.thought = random.choice(PET_CAPPED_THOUGHTS)

        return ("pet_happy" if self.happiness >= 70 else "pet_calm"), self.thought

    def clean(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… clean up in the morning."
        rem = self.cooldown_remaining("clean", now)
        if rem > 0:
            return None, f"Still drying… ({rem:.1f}s)"

        self._set_cooldown("clean", None, now)
        cleared = self.messes
        self.messes = 0
        self.hygiene = 100.0
        self.happiness = _clamp(self.happiness + (6 if cleared else 2))
        self.xp += 5 if cleared else 1
        self._clear_call_if("mess")
        if cleared:
            self.thought = f"scrubbed {cleared} bug{'s' if cleared != 1 else ''}! {random.choice(CLEAN_THOUGHTS)}"
        else:
            self.thought = random.choice(SPOTLESS_THOUGHTS)
        if cleared:
            self.log(f"Cleaned {cleared} mess{'es' if cleared > 1 else ''}")
        return "clean", self.thought

    def toggle_lights(self) -> Tuple[Optional[str], str]:
        now = time.time()
        rem = self.cooldown_remaining("lights", now)
        if rem > 0:
            return None, f"Switch cooling down… ({rem:.1f}s)"
        self._set_cooldown("lights", None, now)

        if not self.hatched:
            return None, "Seed is still warming up…"

        in_bed, _ = self.schedule_window(now)
        self.lights_off = not self.lights_off

        if self.lights_off:
            self._clear_call_if("lights")
            self.lights_on_sleep_since = None
            if in_bed:
                self.asleep = True
                self.nap_until = None
                self.thought = "goodnight… entering low-power mode."
                self.log("Lights off for bedtime")
                return "sleep_start", self.thought
            if self.energy < 40.0:
                self.asleep = True
                self.nap_until = now + 7200.0  # up to 2h nap
                self.thought = "curling up for a daytime nap…"
                self.log("Started a daytime nap")
                return "nap_start", self.thought
            self.thought = "lights off (not sleepy yet!)"
            return None, self.thought
        else:
            if self.asleep:
                self.asleep = False
                self.nap_until = None
                self.lights_on_sleep_since = None
                self.happiness = _clamp(self.happiness - 15)
                self.thought = "hey! I was still sleeping!"
                self.log("Woken up early (-15 happiness)")
                return "early_wake", self.thought
            self.thought = "lights back on!"
            return None, self.thought

    def give_medicine(self) -> Tuple[Optional[str], str]:
        now = time.time()
        rem = self.cooldown_remaining("heal", now)
        if rem > 0:
            return None, f"Medicine cooldown: {int(rem)}s"

        if self.is_critical:
            self._set_cooldown("heal", None, now)
            self.doses_given += 1
            if self._try_critical_recovery():
                return "wake", self.thought
            need = max(0, 3 - self.doses_given)
            msg = f"Dose {self.doses_given}/3 given! ({need} left; keep FUL>20)"
            self.thought = msg
            return "heal", msg

        if self.sick:
            self._set_cooldown("heal", None, now)
            self.doses_given += 1
            needed = 2 if (self.sick_since is not None and now - self.sick_since > 6 * 3600) else 1
            if self.doses_given >= needed:
                self.sick = False
                self.sick_since = None
                self.doses_given = 0
                self.health = _clamp(self.health + 20)
                self._clear_call_if("sick")
                self.xp += 6
                self.thought = random.choice(CURED_THOUGHTS)
                self.log("Cured sickness with medicine")
                return "heal", self.thought
            self.thought = f"yuck… dose 1/{needed}. Another dose in 90s!"
            return "heal", self.thought

        # Unnecessary meds while healthy
        self._set_cooldown("heal", 10.0, now)
        self.happiness = _clamp(self.happiness - 10)
        self.thought = random.choice(UNNEEDED_MEDS_THOUGHTS)
        self.log("Unnecessary meds (-10 happiness)")
        return "heal", self.thought

    def discipline_scold(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        rem = self.cooldown_remaining("scold", now)
        if rem > 0:
            return None, f"Give Clawd a moment… ({rem:.1f}s)"
        self._set_cooldown("scold", None, now)

        if self.pending_call and self.pending_call.get("fake"):
            self.pending_call = None
            self.discipline = _clamp(self.discipline + 12)
            self.xp += 6
            self.thought = random.choice(SCOLD_RIGHT_THOUGHTS)
            self.log("Disciplined a fake call (+12 discipline)")
            return "scold_right", self.thought

        self.bond = _clamp(self.bond - 10)
        self.happiness = _clamp(self.happiness - 10)
        self.thought = random.choice(SCOLD_WRONG_THOUGHTS)
        self.log("Scolded unfairly (-10 bond, -10 happiness)")
        return "scold_wrong", self.thought

    def start_work(self) -> Tuple[Optional[str], str]:
        now = time.time()
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            left = int(max(0, (self.work_until or now) - now))
            return None, f"Already working ({left}s left)"
        if self.energy < 15:
            self.thought = "too tired to code… need rest!"
            return "tired_block", self.thought
        if self.sick:
            self.thought = "too sick to work! need medicine."
            return "tired_block", self.thought

        self.work_until = now + WORK_SHIFT_DURATION_S
        self.thought = random.choice(WORK_START_THOUGHTS)
        return "work_start", self.thought

    def buy_item(self, item_key: str) -> Tuple[Optional[str], str]:
        now = time.time()
        if item_key not in SHOP_ITEMS:
            return None, f"Unknown shop item: {item_key}"
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            return None, "Busy finishing a work shift!"
        rem = self.cooldown_remaining("shop", now)
        if rem > 0:
            return None, f"Shop cooling down… ({rem:.1f}s)"

        item = SHOP_ITEMS[item_key]
        cost = int(item["cost"])
        if self.credits < cost:
            self.thought = f"need ¢{cost} for {item['label']} — try [W]ork!"
            return "meal_refused", self.thought

        self.refusal_streak = 0
        self._handle_spoiled_fake_call()
        self.credits -= cost
        self._set_cooldown("shop", None, now)

        if item_key == "coffee":
            self.energy = _clamp(self.energy + 25)
            self.happiness = _clamp(self.happiness + 4)
            self.xp += 3
            self.thought = "fresh espresso! (+25 NRG, -¢10)"
            self.log("Bought Coffee (-¢10, +25 NRG)", now)
        elif item_key == "soccer":
            self.happiness = _clamp(self.happiness + 18)
            self.bond = _clamp(self.bond + 4)
            self.weight_tokens = max(2_000, self.weight_tokens - 1_000)
            self.xp += 5
            self._clear_call_if("happiness")
            self.thought = "goal!! (+18 HAP, +4 BND, -1k ctx)"
            self.log("Bought Soccer Ball (-¢15, +18 HAP)", now)
        else:
            # book
            self.discipline = _clamp(self.discipline + 10)
            self.happiness = _clamp(self.happiness + 6)
            self.xp += 10
            self._clear_call_if("happiness")
            self.thought = "good read! (+10 DSC, +10 XP)"
            self.log("Bought Tech Book (-¢20, +10 DSC, +10 XP)", now)

        return str(item["event"]), self.thought

    def exercise(self) -> Tuple[Optional[str], str]:
        if self.asleep:
            return None, "Zzz… Clawd is asleep."
        if self.is_working:
            return None, "Busy finishing a work shift!"
        if self.energy < 15:
            self.thought = "too tired to exercise!"
            return "tired_block", self.thought
        self.weight_tokens = max(2_000, self.weight_tokens - 2_000)
        self.energy = _clamp(self.energy - 15)
        self.happiness = _clamp(self.happiness + 5)
        self.xp += 5
        self._clear_call_if("happiness")
        self.thought = random.choice(EXERCISE_THOUGHTS)
        self.log("Exercised (-2k ctx)")
        return "exercise", self.thought

    def toggle_sitter(self) -> Tuple[str, str]:
        now = time.time()
        if self.sitter_active:
            if self.sitter_since is not None:
                self.age_paused_s += max(0.0, now - self.sitter_since)
            self.sitter_active = False
            self.sitter_since = None
            self.last_tick = now
            self.thought = "welcome back from Sitter mode!"
            return "wake", self.thought
        self.sitter_active = True
        self.sitter_since = now
        self.thought = "Sitter is watching Clawd…"
        return "sitter", self.thought

    def refresh_thought(self, event: Optional[str] = None) -> None:
        if self.deprecated:
            self.thought = f"{self.name} v{self.generation} has been gracefully deprecated."
        elif self.sitter_active:
            self.thought = "Sitter is watching Clawd (decay paused)"
        elif self.is_critical:
            rem = max(0, int(self.critical_window_s - (time.time() - (self.critical_since or time.time()))))
            self.thought = f"CRITICAL {rem // 60:02d}:{rem % 60:02d}! Give [H] meds!"
        elif self.asleep:
            self.thought = random.choice(DREAM_THOUGHTS)
        elif self.is_working:
            left = max(0, int((self.work_until or time.time()) - time.time()))
            self.thought = f"shipping code at desktop… ({left}s)"
        elif self.sick:
            self.thought = "feeling buggy… press [H] for meds"
        elif self.hunger <= 25:
            self.thought = "stomach returned 404 — press [F]!"
        elif self.messes >= 2:
            self.thought = "enclosure needs [C]lean!"
        elif self.energy < 25:
            self.thought = "low battery… press [L] for nap"
        elif self.context_overflow:
            self.thought = "context overflow! try [P] -> Exercise"
        else:
            if event == "christmas" and random.random() < 0.45:
                self.thought = random.choice(CHRISTMAS_THOUGHTS)
            else:
                self.thought = random.choice(IDLE_THOUGHTS)

    def apply_hook_event(self, kind: str, now: Optional[float] = None) -> Tuple[bool, str]:
        """Apply a rate-limited external coding hook event (commit, tests-pass, tests-fail, session-done)."""
        t = time.time() if now is None else now
        if kind not in HOOK_EVENTS:
            raise ValueError(f"Unknown event kind: {kind!r}")
        if self.deprecated:
            return False, f"{self.name} is deprecated; start a new generation first."
        if self.sitter_active:
            return False, f"{self.name} is paused in Sitter mode."

        cd_key = f"event:{kind}"
        rem = self.cooldown_remaining(cd_key, t)
        if rem > 0:
            return False, f"Event '{kind}' rate-limited ({int(rem) + 1}s remaining)."

        self._set_cooldown(cd_key, HOOK_EVENT_COOLDOWN_S, t)
        if kind == "commit":
            self.credits += 5
            self.happiness = _clamp(self.happiness + 4)
            self.xp += 4
            self.pending_reaction = "work_done"
            self.thought = "nice commit! (+¢5)"
            self.log("Git commit landed (+¢5)", t)
            return True, f"{self.name}: commit recorded (+¢5, +4 XP)."
        if kind == "tests-pass":
            self.credits += 6
            self.happiness = _clamp(self.happiness + 6)
            self.xp += 5
            self.pending_reaction = "work_eureka"
            self.thought = "all tests green! (+¢6)"
            self.log("Tests passed (+¢6)", t)
            return True, f"{self.name}: tests-pass recorded (+¢6, +5 XP)."
        if kind == "tests-fail":
            self.happiness = max(15.0, self.happiness - 2.0) if self.happiness > 15.0 else self.happiness
            self.xp += 2
            self.pending_reaction = "ignored"
            self.thought = "red tests -- we'll squash that bug!"
            self.log("Tests failed (cheering you on)", t)
            return True, f"{self.name}: tests-fail recorded (+2 XP)."

        # session-done
        self.credits += 8
        self.happiness = _clamp(self.happiness + 5)
        self.bond = _clamp(self.bond + 2)
        self.xp += 6
        self.pending_reaction = "game_win"
        self.thought = "great coding session! (+¢8)"
        self.log("Coding session wrapped (+¢8)", t)
        return True, f"{self.name}: session-done recorded (+¢8, +6 XP, +2 bond)."

    def status_dict(self) -> Dict[str, Any]:
        """Return a concise, JSON-serializable snapshot for --status / --json."""
        return {
            "name": self.name,
            "generation": self.generation,
            "stage": self.stage,
            "title": self.title,
            "mood": self.mood,
            "age_seconds": round(self.age_seconds),
            "asleep": self.asleep,
            "lights_off": self.lights_off,
            "sick": self.sick,
            "critical": self.is_critical,
            "deprecated": self.deprecated,
            "sitter": self.sitter_active,
            "working": self.is_working,
            "messes": self.messes,
            "credits": self.credits,
            "xp": self.xp,
            "xp_level": self.xp_level,
            "weight_tokens": self.weight_tokens,
            "weight_cap": self.weight_cap,
            "context_overflow": self.context_overflow,
            "pending_call": self.pending_call.get("kind") if self.pending_call else None,
            "traits": list(self.traits),
            "stats": {
                "hunger": round(self.hunger),
                "happiness": round(self.happiness),
                "energy": round(self.energy),
                "hygiene": round(self.hygiene),
                "health": round(self.health),
                "discipline": round(self.discipline),
                "bond": round(self.bond),
            },
            "thought": self.thought,
        }

    # ── Serialization & v1 Migration ─────────────────────────────────────

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = dict(self.extra_fields)
        data.update({
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "generation": self.generation,
            "born_at": self.born_at,
            "last_tick": self.last_tick,
            "age_paused_s": self.age_paused_s,
            "hatched": self.hatched,
            "stage": self.stage,
            "title": self.title,
            "traits": list(self.traits),
            "stats": {
                "hunger": round(self.hunger, 2),
                "happiness": round(self.happiness, 2),
                "energy": round(self.energy, 2),
                "hygiene": round(self.hygiene, 2),
                "health": round(self.health, 2),
                "discipline": round(self.discipline, 2),
                "bond": round(self.bond, 2),
            },
            "weight_tokens": self.weight_tokens,
            "credits": self.credits,
            "xp": self.xp,
            "messes": self.messes,
            "asleep": self.asleep,
            "lights_off": self.lights_off,
            "nap_until": self.nap_until,
            "lights_on_sleep_since": self.lights_on_sleep_since,
            "late_night_logged_day": self.late_night_logged_day,
            "next_mess_at": self.next_mess_at,
            "sick": self.sick,
            "sick_since": self.sick_since,
            "doses_given": self.doses_given,
            "critical_since": self.critical_since,
            "critical_window_s": self.critical_window_s,
            "deprecated": self.deprecated,
            "care_mistakes": self.care_mistakes,
            "late_nights": self.late_nights,
            "happiness_samples": self.happiness_samples,
            "happiness_sum": round(self.happiness_sum, 2),
            "pending_call": self.pending_call,
            "last_fake_roll": self.last_fake_roll,
            "last_sick_roll": self.last_sick_roll,
            "sitter": {"active": self.sitter_active, "since": self.sitter_since},
            "work_until": self.work_until,
            "cooldowns": self.cooldowns,
            "pet_timestamps": self.pet_timestamps,
            "refusal_streak": self.refusal_streak,
            "thought": self.thought,
            "pending_reaction": self.pending_reaction,
            "journal": self.journal,
            "hall_of_fame": self.hall_of_fame,
            "settings": self.settings,
        })
        return data

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "PetState":
        if raw.get("schema_version") == SCHEMA_VERSION:
            stats = raw.get("stats", {})
            sitter = raw.get("sitter", {})
            known = {
                "schema_version", "name", "generation", "born_at", "last_tick", "age_paused_s",
                "hatched", "stage", "title", "traits", "stats", "weight_tokens", "credits", "xp",
                "messes", "asleep", "lights_off", "nap_until", "lights_on_sleep_since",
                "late_night_logged_day", "next_mess_at", "sick", "sick_since", "doses_given",
                "critical_since", "critical_window_s", "deprecated", "care_mistakes", "late_nights",
                "happiness_samples", "happiness_sum", "pending_call", "last_fake_roll", "last_sick_roll",
                "sitter", "work_until", "cooldowns", "pet_timestamps", "refusal_streak",
                "thought", "pending_reaction", "journal", "hall_of_fame", "settings",
            }
            extra = {k: v for k, v in raw.items() if k not in known}
            return cls(
                name=str(raw.get("name", "Clawd")),
                generation=int(raw.get("generation", 1)),
                born_at=float(raw.get("born_at", time.time())),
                last_tick=float(raw.get("last_tick", time.time())),
                age_paused_s=float(raw.get("age_paused_s", 0.0)),
                hatched=bool(raw.get("hatched", True)),
                stage=str(raw.get("stage", "hatchling")),
                title=str(raw.get("title", "Hatchling")),
                traits=list(raw.get("traits", [])),
                hunger=float(stats.get("hunger", 80.0)),
                happiness=float(stats.get("happiness", 80.0)),
                energy=float(stats.get("energy", 80.0)),
                hygiene=float(stats.get("hygiene", 90.0)),
                health=float(stats.get("health", 100.0)),
                discipline=float(stats.get("discipline", 25.0)),
                bond=float(stats.get("bond", 35.0)),
                weight_tokens=int(raw.get("weight_tokens", 5_000)),
                credits=int(raw.get("credits", 15)),
                xp=int(raw.get("xp", 0)),
                messes=int(raw.get("messes", 0)),
                asleep=bool(raw.get("asleep", False)),
                lights_off=bool(raw.get("lights_off", False)),
                nap_until=raw.get("nap_until"),
                lights_on_sleep_since=raw.get("lights_on_sleep_since"),
                late_night_logged_day=raw.get("late_night_logged_day"),
                next_mess_at=raw.get("next_mess_at"),
                sick=bool(raw.get("sick", False)),
                sick_since=raw.get("sick_since"),
                doses_given=int(raw.get("doses_given", 0)),
                critical_since=raw.get("critical_since"),
                critical_window_s=float(raw.get("critical_window_s", 1800.0)),
                deprecated=bool(raw.get("deprecated", False)),
                care_mistakes=int(raw.get("care_mistakes", 0)),
                late_nights=int(raw.get("late_nights", 0)),
                happiness_samples=int(raw.get("happiness_samples", 1)),
                happiness_sum=float(raw.get("happiness_sum", float(stats.get("happiness", 80.0)))),
                pending_call=raw.get("pending_call"),
                last_fake_roll=float(raw.get("last_fake_roll", time.time())),
                last_sick_roll=float(raw.get("last_sick_roll", time.time())),
                sitter_active=bool(sitter.get("active", False)),
                sitter_since=sitter.get("since"),
                work_until=raw.get("work_until"),
                cooldowns=dict(raw.get("cooldowns", {})),
                pet_timestamps=list(raw.get("pet_timestamps", [])),
                refusal_streak=int(raw.get("refusal_streak", 0)),
                thought=str(raw.get("thought", "hello, terminal!")),
                pending_reaction=raw.get("pending_reaction"),
                journal=list(raw.get("journal", [])),
                hall_of_fame=list(raw.get("hall_of_fame", [])),
                settings=dict(raw.get("settings", {"mode": "hd", "bell": False})),
                extra_fields=extra,
            )

        # Migrate v1 save (no schema_version). v1 hunger already stored satiety (100=full, decays down).
        now = time.time()
        born_at = float(raw.get("born_at", now))
        last_tick = float(raw.get("last_tick", now))
        age = max(0.0, now - born_at)
        stage = "hatchling"
        for s_key, min_age, *_ in STAGES:
            if age >= min_age:
                stage = s_key
        title = "Hatchling"
        traits: List[str] = []
        if stage == "junior":
            title = "Junior"
        elif stage == "teen":
            title = "Intern"
        elif stage == "adult":
            title = "Rubber Duck"
            traits = ["rubber_duck"]
        elif stage == "elder":
            title = "Emeritus Rubber Duck"
            traits = ["rubber_duck"]

        sleeping = bool(raw.get("sleeping", False))
        sick = bool(raw.get("sick", False))
        cap = STAGE_MAP[stage][5]
        hap = float(raw.get("happiness", 85.0))

        migrated = cls(
            name=str(raw.get("name", "Clawd")),
            born_at=born_at,
            last_tick=last_tick,
            hatched=True,
            stage=stage,
            title=title,
            traits=traits,
            hunger=float(raw.get("hunger", 82.0)),
            happiness=hap,
            energy=float(raw.get("energy", 88.0)),
            hygiene=float(raw.get("hygiene", 92.0)),
            health=70.0 if sick else 100.0,
            discipline=20.0,
            bond=30.0,
            weight_tokens=cap // 2,
            credits=15,
            xp=int(raw.get("xp", 0)),
            messes=int(raw.get("messes", 0)),
            asleep=sleeping,
            lights_off=sleeping,
            sick=sick,
            sick_since=last_tick if sick else None,
            happiness_samples=1,
            happiness_sum=hap,
            thought=str(raw.get("thought", "upgraded to v2!")),
        )
        migrated.log("Migrated save from v1 -> v2", now)
        return migrated


class StateLockedError(RuntimeError):
    """Raised when another clawd-pet process holds the lock on the save file."""


class StateLock:
    """Cross-platform advisory file lock for a clawd-pet state file."""

    def __init__(self, state_path: Path, timeout: float = 0.0) -> None:
        self.lock_path = state_path.with_suffix(state_path.suffix + ".lock")
        self.timeout = max(0.0, timeout)
        self._fh: Optional[Any] = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+b")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if sys.platform == "win32":
                    fh.seek(0)
                    if fh.tell() == 0 and os.fstat(fh.fileno()).st_size == 0:
                        fh.write(b"0")
                        fh.flush()
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fh = fh
                return
            except OSError:
                if time.monotonic() >= deadline:
                    fh.close()
                    raise StateLockedError(
                        f"Another clawd-pet instance is already using {self.lock_path.with_suffix('')}."
                    )
                time.sleep(0.05)

    def release(self) -> None:
        if self._fh is None:
            return
        fh = self._fh
        self._fh = None
        try:
            if sys.platform == "win32":
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            fh.close()

    def __enter__(self) -> "StateLock":
        self.acquire()
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.release()


def get_state_path(override: Optional[str] = None) -> Path:
    if override:
        return Path(override).expanduser()
    env = os.environ.get("CLAWD_PET_STATE")
    if env:
        return Path(env).expanduser()
    if DEFAULT_STATE_PATH.exists():
        return DEFAULT_STATE_PATH
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "clawd-pet" / "state.json"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            return Path(xdg).expanduser() / "clawd-pet" / "state.json"
    return DEFAULT_STATE_PATH


def load_state(
    path: Optional[Path] = None,
    name: Optional[str] = None,
    now: Optional[float] = None,
    readonly: bool = False,
) -> PetState:
    target = path or get_state_path()
    t = time.time() if now is None else now
    if target.exists():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            is_v1 = raw.get("schema_version") != SCHEMA_VERSION
            if is_v1 and not readonly:
                bak = target.with_name("state.v1.bak")
                if not bak.exists():
                    shutil.copy2(target, bak)
            state = PetState.from_dict(raw)
            if name:
                state.name = name
            state.simulate_offline(now=t)
            if is_v1 and not readonly:
                save_state(state, target)
            return state
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            if not readonly:
                corrupt = target.with_name(f"state.corrupt-{int(t)}.json")
                try:
                    target.replace(corrupt)
                except OSError:
                    pass
            fresh = PetState(name=name or "Clawd", born_at=t, last_tick=t, thought="Save was corrupt — started a new egg!")
            fresh.log("Recovered from corrupt save file", t)
            return fresh

    fresh = PetState(name=name or "Clawd", born_at=t, last_tick=t, thought="hello, terminal!")
    fresh.log("Clawd arrived in the terminal", t)
    return fresh


def save_state(state: PetState, path: Optional[Path] = None) -> None:
    target = path or get_state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    payload = json.dumps(state.to_dict(), indent=2) + "\n"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, target)
