"""Organic animation & behavior engine for Clawd Pet.

Only this module selects which animation plays. The player can never manually
pick or cycle animations in the Tamagotchi.

Priority stack (highest preempts):
  critical > sleeping/sitter > lifecycle > scripted reaction > mini-game > attention call > ambient
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .animations import ANIM_CATALOG, Anim, active_seasonal_event
from .pet import PetState
from .pixel_renderer import STAGE_W, PixelAnimation, PixelGrid, get_pixel_animation
from .sprites import ANIMATIONS as COMPACT_ANIMATIONS, Pose
from .transitions import CENTER_LEFT, STEP_S, InBetween, draw, hop_to, join, neutral_left, shift_columns, walk_to

SCENE_SLIDE_S = 0.7
WALK_MOVING_SHARE = 24 / 28  # frames of the walk clip left after its standing start or end


@dataclass
class ClipSpec:
    anim_id: str
    loops: int = 1                # 0 = loop until replaced
    fps_scale: float = 1.0
    flip: bool = False
    prop: str = ""                # optional prop drawn beside Clawd (e.g. '◉' meal, '◈' snack)
    compact_override: str = ""    # optional compact sequence override (e.g. 'eat', 'squint')
    lock_input: bool = False      # block care actions while this reaction plays
    enter_dx: int = 0             # columns off-center at the start, closing to 0 over enter_s
    enter_s: float = 0.0
    exit_dx: int = 0              # columns off-center at the end, opening from 0 over exit_s
    exit_s: float = 0.0
    at_edge: bool = False         # peek in from the stage edge instead of standing centered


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
        self.in_betweens: List[InBetween] = []   # drawn frames shown until started_at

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
        clip = ClipSpec(
            anim_id=anim_id,
            loops=loops,
            flip=flip,
            prop=prop,
            compact_override=compact_override,
        )
        now = time.monotonic()
        if self.override_game is None:
            settled, prev_offset = self._is_neutral_frame(now), self._standing_offset(now)
            self.override_game = clip
            self._connect(None, clip, now, settled, prev_offset)
        else:
            # Cut straight between game cues so reaction timing stays fair
            self.override_game = clip
            self.in_betweens = []
            self.started_at = now
        self.cycle_count = 0

    def clear_minigame_clip(self) -> None:
        now = time.monotonic()
        settled, prev_offset = self._is_neutral_frame(now), self._stage_offset()
        self.override_game = None
        self._connect(None, self.current, now, settled, prev_offset)
        self.cycle_count = 0

    def _stage_offset(self) -> int:
        return 0 if self.override_game is not None else self.x_offset

    def _standing_offset(self, now: float) -> int:
        """How far off center Clawd is right now, counting a walk on or off the stage."""
        return self._stage_offset() + self._travel_dx(self.active_clip(), now)

    def _is_neutral_frame(self, now: float) -> bool:
        """True when Clawd is standing in the neutral pose, so any clip can follow."""
        if now < self.started_at and self.in_betweens:
            return False
        px, idx, clip = self.current_hd_frame(now)
        if px is None:
            return True
        neutral = get_pixel_animation("look_around")
        assert neutral is not None
        rows = max(px.h, neutral.h) // 2 + 1
        shown = px.compose_frame(idx, target_w=STAGE_W, target_h_rows=rows, flip=clip.flip)
        shown = shift_columns(shown, -px.fit_offset(STAGE_W, clip.flip))
        return shown == neutral.compose_frame(0, target_w=STAGE_W, target_h_rows=rows)

    def _connect(
        self, prev: Optional[ClipSpec], clip: ClipSpec, now: float, settled: bool, prev_offset: int
    ) -> None:
        """Queue the in-betweens leading into `clip` and start it once they have played.

        `prev` is the clip that just played to its end, or None when it was cut short; `settled`
        tells whether a cut-short clip happened to be in the neutral pose. `prev_offset` is how
        far off center Clawd was standing.
        """
        self.in_betweens = []
        self.started_at = now
        px = get_pixel_animation(clip.anim_id)
        meta = ANIM_CATALOG.get(clip.anim_id)
        if px is None or meta is None:
            return
        offset = self._stage_offset()
        src, dst = CENTER_LEFT + prev_offset, neutral_left(px, clip.flip, offset)
        frames: List[InBetween] = []
        prev_px = get_pixel_animation(prev.anim_id) if prev else None
        if prev is not None and prev_px is not None:
            leave = ANIM_CATALOG[prev.anim_id].leave
            if "offstage" not in (leave, meta.enter) and not prev.exit_dx and not clip.enter_dx:
                frames += join(leave, prev_px, prev.flip, prev_offset, leaving=True)
                frames += walk_to(src, dst)
                frames += join(meta.enter, px, clip.flip, offset, leaving=False)
        else:
            hop = not settled or src != dst
            if hop:
                frames += hop_to(src, dst)
            if not hop or meta.enter != "crouch":
                frames += join(meta.enter, px, clip.flip, offset, leaving=False)
        self.in_betweens = frames
        self.started_at = now + len(frames) * STEP_S

    def _play(self, clip: ClipSpec, now: float, finished: bool) -> None:
        """Make `clip` current; `finished` means the outgoing clip reached its own end."""
        prev = self.current
        settled = finished or self._is_neutral_frame(now)
        prev_offset = self._standing_offset(now)
        px = get_pixel_animation(clip.anim_id)
        if ANIM_CATALOG[clip.anim_id].enter == "offstage":
            self.x_offset = 0
        elif px is not None:
            # Clawd stays where a wide clip made him stand instead of slipping back afterwards
            self.x_offset = px.fit_offset(STAGE_W, clip.flip, self.x_offset)
        self.current = clip
        self._connect(prev if finished else None, clip, now, settled, prev_offset)

    def _start_chain(self, clips: List[ClipSpec], now: Optional[float] = None, finished: bool = False) -> None:
        if not clips:
            return
        t = time.monotonic() if now is None else now
        self._play(clips[0], t, finished or self._is_current_finished(t))
        self.chain = list(clips[1:])
        self.cycle_count = 0

        # Compute input lock duration if first clip locks care actions
        lock_s = 0.0
        for clip in clips:
            if clip.lock_input:
                lock_s += self._clip_duration(clip)
        if lock_s > 0:
            self.busy_until = max(self.busy_until, self.started_at + min(lock_s, 3.5))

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
        if meta.enter == "offstage":
            return self._offstage_scene(meta, flip, fps_scale)
        if picked == "run":
            return [ClipSpec("run", loops=2, flip=flip), ClipSpec("jump", loops=1)]
        if mood == "Tired":
            return [ClipSpec(picked, loops=0 if picked == "sway" else 1, fps_scale=fps_scale, compact_override="sleepy")]
        return [ClipSpec(picked, loops=meta.loops, fps_scale=fps_scale, flip=flip)]

    def _offstage_scene(self, meta: Anim, flip: bool, fps_scale: float) -> List[ClipSpec]:
        """Clawd walks off, the scene plays on the empty stage, then he walks back on."""
        # Cover ground only while his legs move: the walk clip starts and ends standing still
        walk_s = self._clip_duration(ClipSpec("walk", loops=1, fps_scale=1.6)) * WALK_MOVING_SHARE
        scene = ClipSpec(meta.id, loops=meta.loops, fps_scale=fps_scale, flip=flip)
        if meta.id == "lurking":
            # Peeks in from the edge he left through
            side = 1 if flip else -1
            scene.at_edge = True
            back = side
        else:
            # Rides through in the direction the scene faces
            side = -1 if flip else 1
            back = -side
            scene.enter_dx, scene.exit_dx = -side * STAGE_W, side * STAGE_W
            scene.enter_s = scene.exit_s = SCENE_SLIDE_S
        return [
            ClipSpec("walk", loops=1, fps_scale=1.6, flip=side < 0, exit_dx=side * STAGE_W, exit_s=walk_s),
            scene,
            ClipSpec("walk", loops=1, fps_scale=1.6, flip=back > 0, enter_dx=back * STAGE_W, enter_s=walk_s),
        ]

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
                        self._play(self.chain.pop(0), t, finished=self._is_current_finished(t))
                    else:
                        self._start_chain([ClipSpec("dizzy", loops=0)], now=t)
            return

        # Advance active one-shot chain
        if self.current.loops > 0 and self._is_current_finished(t):
            if self.chain:
                self._play(self.chain.pop(0), t, finished=True)
                return
            # Fall through to lower priorities
            self._play(ClipSpec("sway", loops=0), t, finished=True)

        # Priority 5: Late-night coding when lights left on past bedtime
        in_bed, drowsy = state.schedule_window(time.time())
        if in_bed and not state.lights_off and state.energy > 30.0:
            if self.current.loops == 0 and self.current.anim_id != "late_night_coding":
                self._start_chain([ClipSpec("late_night_coding", loops=0)], now=t)
            return

        switch_due = (
            self.current.loops == 0
            and t >= self.next_ambient_switch
            and self._is_loop_complete(self.next_ambient_switch, t)
        )

        # Priority 6: Pending attention call (point periodically)
        if state.pending_call is not None and switch_due:
            self.next_ambient_switch = t + 5.5
            self._start_chain([ClipSpec("point", loops=1, flip=self.rng.choice([True, False]))], now=t, finished=True)
            return

        # Priority 7: Bedtime drowsiness
        if drowsy and switch_due:
            self.next_ambient_switch = t + 7.0
            self._start_chain([ClipSpec("sway", loops=0, fps_scale=0.7, compact_override="sleepy")], now=t, finished=True)
            return

        # Priority 8: Mood-driven ambient picker
        if switch_due:
            self._start_chain(self._pick_ambient(state, t), now=t, finished=True)

        # Gentle horizontal wandering during walk / crab_walk / run
        crossing = bool(self.current.enter_dx or self.current.exit_dx)
        walking = not crossing and self.current.anim_id in ("walk", "crab_walk", "run")
        if walking and t - self._last_walk_step >= 0.35 and not self._is_neutral_frame(t) and t >= self.started_at:
            self._last_walk_step = t
            step = -1 if self.current.flip else 1
            nxt_x = self.x_offset + step
            if abs(nxt_x) <= 6:
                self.x_offset = nxt_x
            else:
                self.x_offset = max(-6, min(6, self.x_offset))

    def _is_loop_complete(self, due: float, now: float) -> bool:
        """True once the looping clip that was playing at `due` has reached its last frame.

        Loops start and end on Clawd's neutral pose, so waiting avoids cutting them mid-sway.
        """
        if due <= self.started_at:
            return True
        meta = self.current_anim()
        first_pass = self._clip_duration(self.current)
        elapsed = due - self.started_at
        if elapsed <= first_pass:
            return now >= self.started_at + first_pass
        px = get_pixel_animation(meta.id)
        n_frames = len(px.frames) if px else 1
        loop_s = first_pass * (n_frames - min(meta.loop_start, n_frames - 1)) / n_frames
        loops_done = math.ceil((elapsed - first_pass) / loop_s)
        return now >= self.started_at + first_pass + loops_done * loop_s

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
        if clip.loops > 0:
            # Drawing runs a moment after update(): hold the last frame instead of flashing the first
            idx = min(idx, n_frames * clip.loops - 1)
        if idx >= n_frames:
            loop_start = min(max(0, meta.loop_start), n_frames - 1)
            loop_length = n_frames - loop_start
            idx = loop_start + (idx - n_frames) % loop_length
        return px, idx, clip

    def compose_stage(self, now: float, w: int, rows: int, dim: bool = False) -> Tuple[Optional[PixelGrid], ClipSpec]:
        """Return the HD picture for this moment: a drawn in-between or the clip's own frame."""
        px, idx, clip = self.current_hd_frame(now)
        if now < self.started_at and self.in_betweens:
            count = len(self.in_betweens)
            # Clamp both ends: float rounding can leave a sliver of time before or after the frames
            left_to_play = min(count, max(1, math.ceil((self.started_at - now) / STEP_S - 1e-6)))
            frame = self.in_betweens[count - left_to_play]
            return draw(frame, w, rows, dim=dim), clip
        if px is None:
            return None, clip
        grid = px.compose_frame(
            idx, dim=dim, target_w=w, target_h_rows=rows, flip=clip.flip, x_offset=self._stage_offset()
        )
        if clip.at_edge:
            left = px.stage_left(w, clip.flip, self._stage_offset())
            return shift_columns(grid, w - px.w - left if clip.flip else -left), clip
        return shift_columns(grid, self._travel_dx(clip, now)), clip

    def _travel_dx(self, clip: ClipSpec, now: float) -> int:
        elapsed = max(0.0, now - self.started_at)
        if clip.enter_dx and elapsed < clip.enter_s:
            return round(clip.enter_dx * (1.0 - elapsed / clip.enter_s))
        if clip.exit_dx:
            remaining = max(0.0, self._clip_duration(clip) - elapsed)
            if remaining < clip.exit_s:
                return round(clip.exit_dx * (1.0 - remaining / clip.exit_s))
        return 0

    def current_compact_pose(self, now: Optional[float] = None) -> Tuple[Pose, ClipSpec]:
        t = time.monotonic() if now is None else now
        clip = self.active_clip()
        meta = ANIM_CATALOG.get(clip.anim_id, ANIM_CATALOG["sway"])
        seq_name = clip.compact_override or meta.compact
        seq = COMPACT_ANIMATIONS.get(seq_name, COMPACT_ANIMATIONS["idle"])
        total = sum(p.duration for p in seq)
        if total <= 0:
            return seq[0], clip
        elapsed = (max(0.0, t - self.started_at) * max(0.25, clip.fps_scale)) % total
        acc = 0.0
        for pose in seq:
            acc += pose.duration
            if elapsed < acc:
                return pose, clip
        return seq[-1], clip
