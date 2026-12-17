"""Three playable terminal mini-games for Clawd Pet (Which Way?, Ship It!, Hula Hop)."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .behavior import BehaviorEngine
from .pet import PetState, _clamp


@dataclass
class MiniGameResult:
    summary: str
    end_event: str


class MiniGame:
    """Base interface for inline TUI mini-games."""

    title: str = "Mini-Game"

    def __init__(self, state: PetState, behavior: BehaviorEngine, rng: Optional[random.Random] = None) -> None:
        self.state = state
        self.behavior = behavior
        self.rng = rng or random.Random()
        self.done: bool = False
        self.result: Optional[MiniGameResult] = None

    def handle_key(self, key: str, ts: float) -> None:
        raise NotImplementedError

    def update(self, now: float) -> None:
        raise NotImplementedError

    def hud_lines(self, width: int) -> List[str]:
        raise NotImplementedError

    def cancel(self) -> None:
        self.done = True
        self.behavior.clear_minigame_clip()


class WhichWayGame(MiniGame):
    """5-round direction guessing game using look_around -> turn -> point (flipped for left)."""

    title = "Which Way?"

    def __init__(self, state: PetState, behavior: BehaviorEngine, rng: Optional[random.Random] = None) -> None:
        super().__init__(state, behavior, rng)
        self.round = 1
        self.total_rounds = 5
        self.score = 0
        self.phase = "cue"  # cue | reveal_turn | reveal_point
        self.phase_since = time.monotonic()
        self.target_dir = self.rng.choice(["left", "right"])
        self.guess: Optional[str] = None
        self.status = "Watch closely… press ← or →!"
        self.behavior.set_minigame_clip("look_around", loops=0)

    def handle_key(self, key: str, ts: float) -> None:
        if key in ("escape", "q"):
            self.cancel()
            return
        if self.phase != "cue" or self.guess is not None:
            return
        if key in ("left", "a"):
            self.guess = "left"
        elif key in ("right", "d"):
            self.guess = "right"
        else:
            return

        self.phase = "reveal_turn"
        self.phase_since = ts
        self.status = f"Guessed {'← LEFT' if self.guess == 'left' else 'RIGHT →'}…"
        self.behavior.set_minigame_clip("turn", loops=1)

    def update(self, now: float) -> None:
        if self.done:
            return
        elapsed = now - self.phase_since
        if self.phase == "reveal_turn" and elapsed >= 0.45:
            self.phase = "reveal_point"
            self.phase_since = now
            flip = self.target_dir == "left"
            self.behavior.set_minigame_clip("point", loops=1, flip=flip)
            if self.guess == self.target_dir:
                self.score += 1
                self.status = f"Nice! Clawd pointed {self.target_dir.upper()}!"
            else:
                self.status = f"Nope! Clawd pointed {self.target_dir.upper()}."
        elif self.phase == "reveal_point" and elapsed >= 1.1:
            if self.round >= self.total_rounds:
                self._finish()
            else:
                self.round += 1
                self.guess = None
                self.target_dir = self.rng.choice(["left", "right"])
                self.phase = "cue"
                self.phase_since = now
                self.status = "Watch closely… press ← or →!"
                self.behavior.set_minigame_clip("look_around", loops=0)

    def _finish(self) -> None:
        self.done = True
        self.behavior.clear_minigame_clip()
        mult = 1.5 if "vibe_coder" in self.state.traits else 1.0
        if self.score == self.total_rounds:
            hap = int(round(25 * mult))
            self.state.happiness = _clamp(self.state.happiness + hap)
            self.state.bond = _clamp(self.state.bond + 5)
            self.state.xp += 12
            self.state.log(f"Which Way? perfect 5/5 (+{hap} HAP)")
            self.result = MiniGameResult(f"PERFECT 5/5! (+{hap} HAP)", "game_perfect")
        elif self.score >= 3:
            hap = int(round(15 * mult))
            self.state.happiness = _clamp(self.state.happiness + hap)
            self.state.bond = _clamp(self.state.bond + 2)
            self.state.xp += 8
            self.state.log(f"Which Way? won {self.score}/5 (+{hap} HAP)")
            self.result = MiniGameResult(f"Won {self.score}/5! (+{hap} HAP)", "game_win")
        else:
            self.state.happiness = _clamp(self.state.happiness + 4)
            self.state.xp += 3
            self.result = MiniGameResult(f"Scored {self.score}/5 — next time!", "game_loss")

    def hud_lines(self, width: int) -> List[str]:
        l1 = f" Which Way?  Round {self.round}/{self.total_rounds}  Score: {self.score}"
        l2 = f" {self.status}"
        l3 = " [←] Left   [→] Right   [Esc] Exit"
        return [l1[:width], l2[:width], l3[:width]]


class ShipItGame(MiniGame):
    """20s reaction typing game on laptop: squash BUG [key] before timeout."""

    title = "Ship It!"
    KEYS = list("ASDFJKL")

    def __init__(self, state: PetState, behavior: BehaviorEngine, rng: Optional[random.Random] = None) -> None:
        super().__init__(state, behavior, rng)
        now = time.monotonic()
        self.end_at = now + 20.0
        self.hits = 0
        self.misses = 0
        self.streak = 0
        self.phase = "prompt"  # prompt | compile | react
        self.phase_until = now
        self.target_key = self.rng.choice(self.KEYS)
        self.prompt_deadline = now + 0.90
        self.status = f"BUG [{self.target_key}] — smash it!"
        self.behavior.set_minigame_clip("laptop", loops=0, prop=f"BUG[{self.target_key}]")

    def _window_s(self) -> float:
        return max(0.40, 0.90 - 0.04 * self.hits)

    def _next_prompt(self, now: float) -> None:
        self.phase = "prompt"
        self.target_key = self.rng.choice(self.KEYS)
        self.prompt_deadline = now + self._window_s()
        self.status = f"BUG [{self.target_key}] — smash it!"
        self.behavior.set_minigame_clip("laptop", loops=0, prop=f"BUG[{self.target_key}]")

    def handle_key(self, key: str, ts: float) -> None:
        if key in ("escape", "q"):
            self.cancel()
            return
        if self.phase != "prompt":
            return
        upper = key.upper()
        if upper not in self.KEYS:
            return

        if upper == self.target_key:
            self.hits += 1
            self.streak += 1
            if self.streak % 5 == 0:
                self.phase = "react"
                self.phase_until = ts + 0.75
                self.status = f"EUREKA! {self.streak}-streak!"
                self.behavior.set_minigame_clip("eureka", loops=1)
            elif self.hits % 4 == 0:
                self.phase = "compile"
                self.phase_until = ts + 0.45
                self.status = "compiling…"
                self.behavior.set_minigame_clip("think", loops=1)
            else:
                self._next_prompt(ts)
        else:
            self.misses += 1
            self.streak = 0
            self.phase = "react"
            self.phase_until = ts + 0.55
            self.status = f"Wrong key ({upper})! Expected {self.target_key}."
            self.behavior.set_minigame_clip("facepalm", loops=1, compact_override="squint")

    def update(self, now: float) -> None:
        if self.done:
            return
        if now >= self.end_at:
            self._finish()
            return
        if self.phase == "prompt" and now >= self.prompt_deadline:
            self.misses += 1
            self.streak = 0
            self.phase = "react"
            self.phase_until = now + 0.55
            self.status = f"Timeout on [{self.target_key}]!"
            self.behavior.set_minigame_clip("facepalm", loops=1, compact_override="squint")
        elif self.phase in ("compile", "react") and now >= self.phase_until:
            self._next_prompt(now)

    def _finish(self) -> None:
        self.done = True
        self.behavior.clear_minigame_clip()
        mult = 1.5 if "vibe_coder" in self.state.traits else 1.0
        hap = int(round(10 * mult))
        self.state.credits += self.hits
        self.state.discipline = _clamp(self.state.discipline + 3)
        self.state.happiness = _clamp(self.state.happiness + hap)
        self.state.xp += 4 + self.hits
        self.state.log(f"Ship It! {self.hits} bugs squashed (+¢{self.hits})")

        if self.hits > 0 and self.misses == 0:
            self.result = MiniGameResult(f"FLAWLESS! {self.hits} hits (+¢{self.hits})", "game_spark")
        elif self.hits >= 5:
            self.result = MiniGameResult(f"Shipped! {self.hits} hits (+¢{self.hits})", "game_win")
        else:
            self.result = MiniGameResult(f"Shipped {self.hits} hits (+¢{self.hits})", "game_loss")

    def hud_lines(self, width: int) -> List[str]:
        rem = max(0.0, self.end_at - time.monotonic())
        l1 = f" Ship It!  {rem:4.1f}s  Hits:{self.hits}  Streak:{self.streak}"
        l2 = f" {self.status}"
        l3 = " Keys: A S D F J K L   [Esc] Exit"
        return [l1[:width], l2[:width], l3[:width]]


class HulaHopGame(MiniGame):
    """24-beat rhythm game at ~100 BPM on hula; combo >= 10 -> dance_happy; FC -> breakdance."""

    title = "Hula Hop"
    BEAT_S = 0.60  # 100 BPM
    TOTAL_BEATS = 24
    TRACK_W = 38
    TARGET_COL = 6

    def __init__(self, state: PetState, behavior: BehaviorEngine, rng: Optional[random.Random] = None) -> None:
        super().__init__(state, behavior, rng)
        now = time.monotonic()
        self.start_at = now + 1.2  # 2-beat lead-in
        self.beats = [self.start_at + i * self.BEAT_S for i in range(self.TOTAL_BEATS)]
        self.judged: List[Optional[str]] = [None] * self.TOTAL_BEATS
        self.combo = 0
        self.max_combo = 0
        self.consec_miss = 0
        self.hits = 0
        self.last_judge = "Press [Space] when ● hits [ ]!"
        self.behavior.set_minigame_clip("hula", loops=0)

    def _register_miss(self) -> None:
        self.combo = 0
        self.consec_miss += 1
        self.last_judge = "MISS!"
        if self.behavior.override_game and self.behavior.override_game.anim_id != "hula":
            self.behavior.set_minigame_clip("hula", loops=0)
        if self.consec_miss >= 3:
            self._finish(early_dizzy=True)

    def handle_key(self, key: str, ts: float) -> None:
        if key in ("escape", "q"):
            self.cancel()
            return
        if key != " ":
            return

        # Find nearest unjudged beat
        best_i: Optional[int] = None
        best_err = 999.0
        for i, bt in enumerate(self.beats):
            if self.judged[i] is not None:
                continue
            err = abs(ts - bt)
            if err < best_err:
                best_err = err
                best_i = i

        if best_i is None or best_err > 0.22:
            return

        if best_err <= 0.06:
            self.judged[best_i] = "perfect"
            self.hits += 1
            self.combo += 1
            self.consec_miss = 0
            self.max_combo = max(self.max_combo, self.combo)
            self.last_judge = f"PERFECT! ({self.combo}x)"
        elif best_err <= 0.13:
            self.judged[best_i] = "good"
            self.hits += 1
            self.combo += 1
            self.consec_miss = 0
            self.max_combo = max(self.max_combo, self.combo)
            self.last_judge = f"GOOD! ({self.combo}x)"
        else:
            self.judged[best_i] = "miss"
            self._register_miss()
            return

        if self.combo >= 10 and self.behavior.override_game and self.behavior.override_game.anim_id == "hula":
            self.behavior.set_minigame_clip("dance_happy", loops=0)

    def update(self, now: float) -> None:
        if self.done:
            return
        for i, bt in enumerate(self.beats):
            if self.judged[i] is None and now - bt > 0.15:
                self.judged[i] = "miss"
                self._register_miss()
                if self.done:
                    return
        if all(j is not None for j in self.judged):
            self._finish(early_dizzy=False)

    def _finish(self, early_dizzy: bool) -> None:
        self.done = True
        self.behavior.clear_minigame_clip()
        mult = 1.5 if "vibe_coder" in self.state.traits else 1.0

        if early_dizzy:
            self.state.happiness = _clamp(self.state.happiness + 4)
            self.state.log("Hula Hop tripped (3 misses)")
            self.result = MiniGameResult("Tripped! 3 misses in a row.", "game_dizzy")
            return

        hap = int(round(20 * mult))
        self.state.happiness = _clamp(self.state.happiness + hap)
        self.state.weight_tokens = max(2_000, self.state.weight_tokens - 1_000)
        self.state.xp += 10
        full_combo = self.hits == self.TOTAL_BEATS
        if full_combo:
            self.state.bond = _clamp(self.state.bond + 6)
            self.state.log(f"Hula Hop FULL COMBO! (+{hap} HAP, -1k ctx)")
            self.result = MiniGameResult(f"FULL COMBO! (+{hap} HAP, -1k ctx)", "game_breakdance")
        else:
            self.state.log(f"Hula Hop {self.hits}/{self.TOTAL_BEATS} (+{hap} HAP)")
            self.result = MiniGameResult(f"Groovy! {self.hits}/{self.TOTAL_BEATS} (+{hap} HAP)", "game_win")

    def hud_lines(self, width: int) -> List[str]:
        now = time.monotonic()
        track = ["·"] * self.TRACK_W
        track[self.TARGET_COL - 1] = "["
        track[self.TARGET_COL] = " "
        track[self.TARGET_COL + 1] = "]"
        # Map beats onto track (18 cols per second)
        speed = 18.0
        for i, bt in enumerate(self.beats):
            if self.judged[i] is not None:
                continue
            col = int(round(self.TARGET_COL + (bt - now) * speed))
            if 0 <= col < self.TRACK_W:
                track[col] = "●"

        l1 = f" Hula Hop  Hits:{self.hits}/{self.TOTAL_BEATS}  Combo:{self.combo}x"
        l2 = "   " + "".join(track)
        l3 = f" {self.last_judge}  ([Space] / [Esc])"
        return [l1[:width], l2[:width], l3[:width]]
