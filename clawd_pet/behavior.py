"""Organic animation & behavior engine for Clawd Pet.

Only this module selects which animation plays. The player can never manually
pick or cycle animations in the Tamagotchi.

Priority stack (highest preempts):
  critical > sleeping/sitter > lifecycle > scripted reaction > mini-game > attention call > ambient
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .animations import ANIM_CATALOG, Anim, active_seasonal_event
from .pet import PetState
from .pixel_renderer import PixelAnimation, get_pixel_animation
from .sprites import ANIMATIONS as COMPACT_ANIMATIONS, Pose


@dataclass
class ClipSpec:
    anim_id: str
    loops: int = 1                # 0 = loop until replaced
    fps_scale: float = 1.0
    flip: bool = False
    prop: str = ""                # optional prop drawn beside Clawd (e.g. '◉' meal, '◈' snack)
    compact_override: str = ""    # optional compact sequence override (e.g. 'eat', 'squint')
    lock_input: bool = False      # block care actions while this reaction plays


# Mood -> weighted ambient clip pool (weights are relative integers)
MOOD_AMBIENT: Dict[str, List[Tuple[str, int]]] = {
    "Ecstatic": [
        ("sway", 2),
        ("dance_happy", 3),
        ("dancing", 2),
        ("run", 2),
        ("crab_walk", 2),
        ("hula", 1),
        ("hula_hoop", 2),
        ("juggling", 2),
        ("flipping", 2),
        ("soccer", 2),
        ("racing_car", 1),
        ("skateboard", 2),
        ("scooter", 2),
        ("bike", 2),
        ("astronaut", 2),
        ("kite", 2),
        ("arcade", 2),
        ("rainbow", 2),
        ("heart", 2),
        ("confetti_happy", 2),
        ("rose", 1),
        ("pool", 1),
        ("dive", 2),
    ],
    "Content": [
        ("sway", 5),
        ("glance", 4),
        ("walk", 2),
        ("crab_walk", 2),
        ("think", 1),
        ("turn", 1),
        ("reading", 2),
        ("notebook", 2),
        ("cooking", 2),
        ("coffee", 1),
        ("headphones", 2),
        ("shades", 2),
        ("bubble", 2),
        ("fishing", 2),
        ("watering", 2),
        ("berry_picking", 2),
        ("blooming", 2),
        ("stretching", 2),
        ("climbing", 1),
        ("hold_up", 1),
        ("kite", 1),
        ("dive", 1),
    ],
    "Bored": [
        ("look_around", 4),
        ("glance", 3),
        ("turn", 2),
        ("think", 2),
        ("walk", 1),
        ("lurking", 3),
        ("reading", 1),
        ("phone", 3),
        ("watch", 3),
        ("bubble", 2),
        ("fishing", 2),
        ("stretching", 2),
        ("hold_up", 1),
        ("hot", 1),
    ],
    "Grumpy": [
        ("disappointed", 3),
        ("glance", 2),
        ("sway", 1),
        ("lurking", 2),
        ("watch", 2),
        ("hot", 2),
    ],
    "Tired": [
        ("meditate", 3),
        ("sway", 2),
        ("coffee", 2),
        ("snooze", 4),
        ("stretching", 2),
        ("pool", 1),
    ],
}

TRAIT_BONUSES: Dict[str, Dict[str, int]] = {
    "staff_engineer": {"desktop_work": 3, "eureka": 3, "coffee": 2, "reading": 2, "notebook": 2, "headphones": 2},
    "vibe_coder": {"hula": 3, "breakdance": 1, "cooking": 3, "racing_car": 2, "arcade": 2, "skateboard": 2, "shades": 2},
    "rubber_duck": {"meditate": 3, "think": 3, "reading": 3, "lurking": 2, "fishing": 2, "watering": 2},
    "night_owl": {"late_night_coding": 3, "coffee": 3, "lurking": 2, "headphones": 2, "phone": 2, "snooze": 2},
}

# Seasonal event -> mood -> weighted ambient clips added while event is active
EVENT_AMBIENT: Dict[str, Dict[str, List[Tuple[str, int]]]] = {
    "christmas": {
        "Ecstatic": [
            ("ice_skating", 4), ("snowboarding", 4), ("snowman", 3), ("gift", 3),
            ("bell", 4), ("sleigh", 4), ("santa", 3), ("cocoa", 2),
        ],
        "Content": [
            ("snowman", 4), ("ice_skating", 3), ("snowboarding", 3), ("gift", 3),
            ("bell", 3), ("cocoa", 4), ("santa", 3), ("sleigh", 3), ("frozen", 2),
        ],
        "Bored": [
            ("snowman", 2), ("ice_skating", 1), ("snowboarding", 2), ("gift", 2),
            ("cocoa", 2), ("shivering", 3), ("frozen", 3),
        ],
        "Grumpy": [
            ("shivering", 3), ("frozen", 3),
        ],
        "Tired": [
            ("cocoa", 3), ("shivering", 2),
        ],
    },
}


class BehaviorEngine:
    """Drives both HD ripped animations and Compact sequences from PetState & gameplay events."""

    def __init__(self, rng: Optional[random.Random] = None, event_override: Optional[str] = None) -> None:
        self.rng = rng or random.Random()
        self.event_override = event_override

        self.current: ClipSpec = ClipSpec("wave", loops=1)
        self.chain: List[ClipSpec] = []          # queued follow-up clips (e.g. sparkler -> confetti)
        self.override_game: Optional[ClipSpec] = None

        self.started_at: float = time.monotonic()
        self.cycle_count: int = 0
        self.last_ambient_id: str = "sway"
        self.next_ambient_switch: float = time.monotonic() + 8.0
        self.busy_until: float = 0.0

        # Horizontal wandering offset in enclosure (-8 .. +8 cols)
        self.x_offset: int = 0
        self.walk_dir: int = 1
        self._last_walk_step: float = time.monotonic()

    def is_busy(self, now: Optional[float] = None) -> bool:
        t = time.monotonic() if now is None else now
        return t < self.busy_until

    def current_anim(self) -> Anim:
        return ANIM_CATALOG.get(self.current.anim_id, ANIM_CATALOG["sway"])

    def active_clip(self) -> ClipSpec:
        return self.override_game if self.override_game is not None else self.current

    def set_minigame_clip(
        self,
        anim_id: str,
        loops: int = 0,
        flip: bool = False,
        prop: str = "",
        compact_override: str = "",
    ) -> None:
        self.override_game = ClipSpec(
            anim_id=anim_id,
            loops=loops,
            flip=flip,
            prop=prop,
            compact_override=compact_override,
        )
        self.started_at = time.monotonic()
        self.cycle_count = 0

    def clear_minigame_clip(self) -> None:
        self.override_game = None
        self.started_at = time.monotonic()
        self.cycle_count = 0

    def _start_chain(self, clips: List[ClipSpec], now: Optional[float] = None) -> None:
        if not clips:
            return
        t = time.monotonic() if now is None else now
        self.current = clips[0]
        self.chain = list(clips[1:])
        self.started_at = t
        self.cycle_count = 0

        # Compute input lock duration if first clip locks care actions
        lock_s = 0.0
        for clip in clips:
            if clip.lock_input:
                lock_s += self._clip_duration(clip)
        if lock_s > 0:
            self.busy_until = max(self.busy_until, t + min(lock_s, 3.5))

    def _clip_duration(self, clip: ClipSpec) -> float:
        meta = ANIM_CATALOG.get(clip.anim_id, ANIM_CATALOG["sway"])
        px = get_pixel_animation(meta.id)
        if px:
            fps = max(1.0, meta.fps * clip.fps_scale)
            return (len(px.frames) / fps) * max(1, clip.loops)
        seq = COMPACT_ANIMATIONS.get(clip.compact_override or meta.compact, COMPACT_ANIMATIONS["idle"])
        return sum(p.duration for p in seq) * max(1, clip.loops)

    def emit(self, event: str, now: Optional[float] = None) -> None:
        """Resolve a semantic gameplay event into a scripted reaction chain."""
        t = time.monotonic() if now is None else now
        mapping: Dict[str, List[ClipSpec]] = {
            "greet":            [ClipSpec("wave", loops=1)],
            "wake":             [ClipSpec("waking_up", loops=1, lock_input=True)],
            "hatch":            [ClipSpec("waking_up", loops=1, lock_input=True), ClipSpec("confetti", loops=1)],
            "evolve":           [ClipSpec("sparkler", loops=1, lock_input=True), ClipSpec("confetti", loops=1)],
            "meal":             [ClipSpec("excited", loops=2, prop="◉", compact_override="eat", lock_input=True)],
            "snack":            [ClipSpec("jump_happy", loops=1, prop="◈", compact_override="squint", lock_input=True)],
            "meal_refused":     [ClipSpec("think", loops=1, lock_input=True), ClipSpec("disappointed", loops=1)],
            "ignored":          [ClipSpec("facepalm", loops=1, compact_override="squint", lock_input=True)],
            "pet_happy":        [ClipSpec("dance_happy", loops=1, compact_override="squint", lock_input=True)],
            "pet_calm":         [ClipSpec("wave", loops=1, compact_override="squint", lock_input=True)],
            "clean":            [ClipSpec("crab_walk", loops=2, lock_input=True), ClipSpec("dance_happy", loops=1)],
            "heal":             [ClipSpec("facepalm", loops=1, compact_override="squint", lock_input=True)],
            "scold_right":      [ClipSpec("disappointed", loops=1, lock_input=True), ClipSpec("meditate", loops=1)],
            "scold_wrong":      [ClipSpec("disappointed", loops=1, lock_input=True)],
            "fake_call_expired":[ClipSpec("facepalm", loops=1)],
            "work_start":       [ClipSpec("desktop_work", loops=0)],
            "work_eureka":      [ClipSpec("eureka", loops=1), ClipSpec("jump_happy", loops=1)],
            "work_done":        [ClipSpec("jump_happy", loops=1)],
            "exercise":         [ClipSpec("run", loops=2, lock_input=True), ClipSpec("jump", loops=1)],
            "sleep_start":      [ClipSpec("walk", loops=1), ClipSpec("sleeping", loops=0)],
            "nap_start":        [ClipSpec("sleeping", loops=0)],
            "early_wake":       [ClipSpec("disappointed", loops=1, lock_input=True)],
            "sitter":           [ClipSpec("meditate", loops=0)],
            "tired_block":      [ClipSpec("dizzy", loops=1, lock_input=True)],
            "game_win":         [ClipSpec("jump_happy", loops=1)],
            "game_perfect":     [ClipSpec("confetti", loops=1)],
            "game_loss":        [ClipSpec("disappointed", loops=1)],
            "game_dizzy":       [ClipSpec("dizzy", loops=1)],
            "game_breakdance":  [ClipSpec("breakdance", loops=1), ClipSpec("confetti", loops=1)],
            "game_spark":       [ClipSpec("sparkler", loops=1), ClipSpec("confetti", loops=1)],
            "shop_coffee":      [ClipSpec("coffee", loops=1, lock_input=True)],
            "shop_soccer":      [ClipSpec("soccer", loops=1, lock_input=True)],
            "shop_book":        [ClipSpec("reading", loops=1, lock_input=True)],
            "quit":             [ClipSpec("wave", loops=1)],
        }
        clips = mapping.get(event)
        if clips:
            self._start_chain(clips, now=t)

    def _pick_ambient(self, state: PetState, now: float) -> List[ClipSpec]:
        mood = state.mood
        pool = list(MOOD_AMBIENT.get(mood, MOOD_AMBIENT["Content"]))

        # Seasonal event animations
        ev = active_seasonal_event(override=self.event_override)
        if ev and ev in EVENT_AMBIENT:
            pool.extend(EVENT_AMBIENT[ev].get(mood, []))

        # Trait biases
        in_bed, _ = state.schedule_window(time.time())
        for trait in state.traits:
            for cid, bonus in TRAIT_BONUSES.get(trait, {}).items():
                if cid == "late_night_coding" and not in_bed:
                    continue
                pool.append((cid, bonus))

        # Never repeat same clip twice in a row (except sway)
        filtered = [(cid, w) for cid, w in pool if cid == "sway" or cid != self.last_ambient_id]
        if not filtered:
            filtered = pool

        total = sum(w for _, w in filtered)
        roll = self.rng.uniform(0, total)
        picked = filtered[0][0]
        acc = 0.0
        for cid, w in filtered:
            acc += w
            if roll <= acc:
                picked = cid
                break

        self.last_ambient_id = picked
        self.next_ambient_switch = now + self.rng.uniform(6.0, 14.0)

        meta = ANIM_CATALOG[picked]
        fps_scale = 0.7 if mood == "Tired" else 1.0
        flip = self.rng.choice([True, False]) if meta.flippable else False

        # Zoomies chain when ecstatic: Run -> Jump
        if picked == "run":
            return [ClipSpec("run", loops=2, flip=flip), ClipSpec("jump", loops=1)]
        if mood == "Tired":
            return [ClipSpec(picked, loops=0 if picked == "sway" else 1, fps_scale=fps_scale, compact_override="sleepy")]
        return [ClipSpec(picked, loops=meta.loops, fps_scale=fps_scale, flip=flip)]

    def update(self, state: PetState, now: Optional[float] = None) -> None:
        """Advance priority stack, drain queued PetState events, and step ambient engine."""
        t = time.monotonic() if now is None else now

        # Drain any simulation-emitted events (evolve, hatch, wake, work_done, fake_call_expired)
        while state.queued_events:
            ev = state.queued_events.pop(0)
            self.emit(ev, now=t)

        # Mini-game owns the stage while active
        if self.override_game is not None:
            return

        # Priority 1: Deprecated / Critical
        if state.deprecated:
            if self.current.anim_id != "sleeping":
                self._start_chain([ClipSpec("sleeping", loops=0)], now=t)
            return

        if state.is_critical:
            if self.current.anim_id != "dizzy" or self.current.fps_scale != 0.5:
                self._start_chain([ClipSpec("dizzy", loops=0, fps_scale=0.5)], now=t)
            return

        # Priority 2: Sitter / Sleeping
        if state.sitter_active:
            if self.current.anim_id != "meditate":
                self._start_chain([ClipSpec("meditate", loops=0)], now=t)
            return

        if state.asleep:
            if self.current.anim_id not in ("sleeping", "walk"):
                self._start_chain([ClipSpec("sleeping", loops=0)], now=t)
            elif self.current.anim_id == "walk" and self._is_current_finished(t):
                self._start_chain([ClipSpec("sleeping", loops=0)], now=t)
            return

        # Priority 3: Active work shift
        if state.is_working:
            if self.current.anim_id != "desktop_work" and self._is_current_finished(t):
                self._start_chain([ClipSpec("desktop_work", loops=0)], now=t)
            elif self.current.anim_id != "desktop_work" and not self.current.lock_input:
                self._start_chain([ClipSpec("desktop_work", loops=0)], now=t)
            return

        # Priority 4: Sick loop (unless a one-shot reaction like medicine facepalm is playing)
        if state.sick:
            if self.current.anim_id != "dizzy" or self.current.loops > 0:
                if self.current.loops == 0 or self._is_current_finished(t):
                    if self.chain:
                        self.current = self.chain.pop(0)
                        self.started_at = t
                    else:
                        self._start_chain([ClipSpec("dizzy", loops=0)], now=t)
            return

        # Advance active one-shot chain
        if self.current.loops > 0 and self._is_current_finished(t):
            if self.chain:
                nxt = self.chain.pop(0)
                self.current = nxt
                self.started_at = t
                return
            # Fall through to lower priorities
            self.current = ClipSpec("sway", loops=0)
            self.started_at = t

        # Priority 5: Late-night coding when lights left on past bedtime
        in_bed, drowsy = state.schedule_window(time.time())
        if in_bed and not state.lights_off and state.energy > 30.0:
            if self.current.loops == 0 and self.current.anim_id != "late_night_coding":
                self._start_chain([ClipSpec("late_night_coding", loops=0)], now=t)
            return

        # Priority 6: Pending attention call (point periodically)
        if state.pending_call is not None and self.current.loops == 0 and t >= self.next_ambient_switch:
            self.next_ambient_switch = t + 5.5
            self._start_chain([ClipSpec("point", loops=1, flip=self.rng.choice([True, False]))], now=t)
            return

        # Priority 7: Bedtime drowsiness
        if drowsy and self.current.loops == 0 and t >= self.next_ambient_switch:
            self.next_ambient_switch = t + 7.0
            self._start_chain([ClipSpec("sway", loops=0, fps_scale=0.7, compact_override="sleepy")], now=t)
            return

        # Priority 8: Mood-driven ambient picker
        if self.current.loops == 0 and t >= self.next_ambient_switch:
            self._start_chain(self._pick_ambient(state, t), now=t)

        # Gentle horizontal wandering during walk / crab_walk / run
        if self.current.anim_id in ("walk", "crab_walk", "run") and t - self._last_walk_step >= 0.35:
            self._last_walk_step = t
            step = -1 if self.current.flip else 1
            nxt_x = self.x_offset + step
            if abs(nxt_x) <= 6:
                self.x_offset = nxt_x
            else:
                self.x_offset = max(-6, min(6, self.x_offset))

    def _is_current_finished(self, now: float) -> bool:
        if self.current.loops == 0:
            return False
        return (now - self.started_at) >= self._clip_duration(self.current)

    def current_hd_frame(self, now: Optional[float] = None) -> Tuple[Optional[PixelAnimation], int, ClipSpec]:
        t = time.monotonic() if now is None else now
        clip = self.active_clip()
        meta = ANIM_CATALOG.get(clip.anim_id, ANIM_CATALOG["sway"])
        px = get_pixel_animation(meta.id)
        if not px:
            return None, 0, clip
        fps = max(1.0, meta.fps * clip.fps_scale)
        idx = max(0, int((t - self.started_at) * fps))
        n_frames = len(px.frames)
        if idx >= n_frames:
            loop_start = min(max(0, meta.loop_start), n_frames - 1)
            loop_length = n_frames - loop_start
            idx = loop_start + (idx - n_frames) % loop_length
        return px, idx, clip

    def current_compact_pose(self, now: Optional[float] = None) -> Tuple[Pose, ClipSpec]:
        t = time.monotonic() if now is None else now
        clip = self.active_clip()
        meta = ANIM_CATALOG.get(clip.anim_id, ANIM_CATALOG["sway"])
        seq_name = clip.compact_override or meta.compact
        seq = COMPACT_ANIMATIONS.get(seq_name, COMPACT_ANIMATIONS["idle"])
        total = sum(p.duration for p in seq)
        if total <= 0:
            return seq[0], clip
        elapsed = ((t - self.started_at) * max(0.25, clip.fps_scale)) % total
        acc = 0.0
        for pose in seq:
            acc += pose.duration
            if elapsed < acc:
                return pose, clip
        return seq[-1], clip
