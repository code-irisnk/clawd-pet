"""Zero-dependency raw-ANSI terminal Tamagotchi UI for the official Clawd mascot.

Strictly driven by BehaviorEngine — the player cannot manually select or cycle
animations. Features full input draining/debouncing, contextual sub-menus,
playable mini-games, Info/Help overlays, Sitter mode, and fixed 15 FPS rendering.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import signal
import sys
import time
from pathlib import Path
from typing import List, Optional, Tuple

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    import msvcrt
else:
    import select
    import termios
    import tty

from .animations import ANIM_CATALOG, active_seasonal_event
from .behavior import BehaviorEngine
from .minigames import HulaHopGame, MiniGame, ShipItGame, WhichWayGame
from .pet import PetState, StateLock, _clamp, get_state_path, load_state, save_state
from .sprites import (
    CLAWD_ACCENT_RGB,
    CLAWD_BODY_RGB,
    RESET,
    fg,
    render_pose,
)

BOX_WIDTH = 46
ENCLOSURE_INNER = BOX_WIDTH - 2
HD_STAGE_ROWS = 19  # fits tallest ripped animation (Confetti 41x37 -> 19 rows) uncropped
TARGET_FPS = 15.0
FRAME_DT = 1.0 / TARGET_FPS

DIM = "\x1b[2m"
BOLD = "\x1b[1m"
GREEN = fg((74, 222, 128))
YELLOW = fg((250, 204, 21))
RED = fg((248, 113, 113))
CYAN = fg((56, 189, 248))
MUTED = fg((148, 163, 184))
WHITE = fg((241, 245, 249))
BORDER = fg((100, 116, 139))
BODY_COL = fg(CLAWD_BODY_RGB)
ACCENT_COL = fg(CLAWD_ACCENT_RGB)

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")

CALL_BADGE = {
    "hunger": "FUL",
    "happiness": "HAP",
    "sick": "SIK",
    "lights": "LGT",
    "mess": "MSS",
    "fake": "CALL",
}


def _strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def _stat_color(val: float) -> str:
    if val >= 60:
        return GREEN
    if val >= 30:
        return YELLOW
    return RED


def _mini_bar(label: str, val: float, width: int = 10) -> Tuple[str, int]:
    filled = max(0, min(width, int(round((val / 100.0) * width))))
    col = _stat_color(val)
    text = f"{MUTED}{label:<3}{RESET} {col}{'█' * filled}{DIM}{'░' * (width - filled)}{RESET} {WHITE}{int(round(val)):>3}{RESET}"
    vis = 3 + 1 + width + 1 + 3
    return text, vis


def _format_age(seconds: float) -> str:
    mins = int(seconds // 60)
    hours = mins // 60
    days = hours // 24
    if days > 0:
        return f"{days}d {hours % 24}h"
    if hours > 0:
        return f"{hours}h {mins % 60}m"
    return f"{mins}m"


def _truncate_ansi(content: str, width: int) -> str:
    """Truncate a string containing ANSI SGR escapes to at most `width` visible chars."""
    if width <= 0:
        return ""
    out: List[str] = []
    vis = 0
    pos = 0
    saw_ansi = False
    for m in ANSI_RE.finditer(content):
        chunk = content[pos : m.start()]
        if chunk:
            take = min(len(chunk), width - vis)
            if take > 0:
                out.append(chunk[:take])
                vis += take
            if vis >= width:
                break
        out.append(m.group(0))
        saw_ansi = True
        pos = m.end()
    if vis < width and pos < len(content):
        out.append(content[pos : pos + (width - vis)])
    if saw_ansi:
        out.append(RESET)
    return "".join(out)


def _fit_box(content: str, width: int = ENCLOSURE_INNER) -> str:
    vis = len(_strip_ansi(content))
    if vis > width:
        return _truncate_ansi(content, width)
    return content + (" " * (width - vis))


def _box_row(content: str, border_col: str = BORDER) -> str:
    return f"{border_col}│{RESET}{_fit_box(content)}{border_col}│{RESET}"


def _parse_keys(raw: bytes) -> List[str]:
    """Parse raw stdin bytes into normalized key tokens (handling escape sequences)."""
    keys: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x1B:
            if i + 2 < n and raw[i + 1] == ord("["):
                code = raw[i + 2]
                if code == ord("C"):
                    keys.append("right")
                elif code == ord("D"):
                    keys.append("left")
                elif code == ord("A"):
                    keys.append("up")
                elif code == ord("B"):
                    keys.append("down")
                i += 3
                continue
            keys.append("escape")
            i += 1
            continue
        if b == 0x03:
            keys.append("ctrl_c")
            i += 1
            continue
        if b in (0x0D, 0x0A):
            keys.append("enter")
            i += 1
            continue
        if b in (0x7F, 0x08):
            keys.append("backspace")
            i += 1
            continue
        ch = chr(b) if 32 <= b < 127 else ""
        if ch:
            keys.append(ch)
        i += 1
    return keys


_WIN_ARROW_MAP = {
    "H": "up",
    "P": "down",
    "K": "left",
    "M": "right",
}


def _enable_windows_vt_mode() -> Optional[int]:
    """Enable ANSI escape processing on Windows stdout and return the previous mode."""
    if not IS_WINDOWS:
        return None
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if handle in (0, -1):
            return None
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return None
        old_mode = int(mode.value)
        new_mode = old_mode | 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        if new_mode != old_mode:
            kernel32.SetConsoleMode(handle, new_mode)
        return old_mode
    except (AttributeError, OSError):
        return None


def _restore_windows_vt_mode(old_mode: Optional[int]) -> None:
    if not IS_WINDOWS or old_mode is None:
        return
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if handle not in (0, -1):
            kernel32.SetConsoleMode(handle, old_mode)
    except (AttributeError, OSError):
        pass


def _parse_windows_key(ch: str, ext: Optional[str] = None) -> Optional[str]:
    """Map a character (and optional extended scan code) from msvcrt.getwch() to a key token."""
    if ch in ("\x00", "\xe0"):
        return _WIN_ARROW_MAP.get(ext) if ext is not None else None
    if ch == "\x1b":
        return "escape"
    if ch == "\x03":
        return "ctrl_c"
    if ch in ("\r", "\n"):
        return "enter"
    if ch in ("\x08", "\x7f"):
        return "backspace"
    if len(ch) == 1 and 32 <= ord(ch) < 127:
        return ch
    return None


def _drain_windows_input() -> List[str]:
    """Non-blocking drain of queued keypresses on Windows via msvcrt."""
    keys: List[str] = []
    while msvcrt.kbhit():
        ch = msvcrt.getwch()
        ext = msvcrt.getwch() if ch in ("\x00", "\xe0") and msvcrt.kbhit() else None
        token = _parse_windows_key(ch, ext)
        if token:
            keys.append(token)
    return keys


SNOW_FLAKES: List[Tuple[int, int, int, str]] = [
    # (base_col, row_phase, speed_div, glyph)
    (3,  0, 2, "."),
    (9,  5, 3, "*"),
    (15, 2, 2, "."),
    (22, 9, 3, "."),
    (28, 4, 2, "*"),
    (35, 1, 3, "."),
    (40, 7, 2, "."),
]


def _overlay_snow(rows: List[str], tick: int, width: int, dim: bool = False) -> List[str]:
    """Sprinkle falling snowflakes into empty space cells without altering row width or sprite pixels."""
    n_rows = len(rows)
    if n_rows == 0:
        return rows
    snow_positions: dict[int, dict[int, str]] = {}
    for col, phase, speed, glyph in SNOW_FLAKES:
        r = (tick // speed + phase) % n_rows
        drift = ((tick // (speed * 3) + phase) % 3) - 1
        c = max(0, min(width - 1, col + drift))
        snow_positions.setdefault(r, {})[c] = glyph

    snow_col = MUTED if dim else fg((203, 213, 225))
    out: List[str] = []
    for r_idx, row in enumerate(rows):
        targets = snow_positions.get(r_idx)
        if not targets:
            out.append(row)
            continue
        # Walk visible columns while preserving ANSI escape sequences verbatim
        parts: List[str] = []
        vis_col = 0
        i = 0
        n = len(row)
        while i < n:
            if row[i] == "\x1b":
                m = ANSI_RE.match(row, i)
                if m:
                    parts.append(m.group(0))
                    i = m.end()
                    continue
            ch = row[i]
            if ch == " " and vis_col in targets:
                parts.append(f"{snow_col}{targets[vis_col]}{RESET}")
            else:
                parts.append(ch)
            vis_col += 1
            i += 1
        out.append("".join(parts))
    return out


class TamagotchiApp:
    def __init__(
        self,
        state_path: Optional[Path] = None,
        name: Optional[str] = None,
        mode: Optional[str] = None,
        bell: Optional[bool] = None,
        event: Optional[str] = None,
    ) -> None:
        self.state_path = state_path
        self.event_override: Optional[str] = event
        self.state: PetState = load_state(path=state_path, name=name)
        self.behavior = BehaviorEngine(event_override=event)
        self.running = True

        saved_mode = self.state.settings.get("mode", "hd")
        chosen = mode if mode in ("hd", "compact") else saved_mode
        self.mode: str = chosen if chosen in ("hd", "compact") else "hd"
        self.state.settings["mode"] = self.mode
        if bell is not None:
            self.state.settings["bell"] = bool(bell)
        self._last_bell_call_since: Optional[float] = (
            float(self.state.pending_call["since"])
            if self.state.pending_call and "since" in self.state.pending_call
            else None
        )
        self._pending_bell: bool = False

        # UI scene: main | feed_menu | play_menu | minigame | info | help | reset_confirm | welcome | deprecated
        self.scene: str = "main"
        self.info_page: int = 0
        self.reset_buf: str = ""
        self.active_game: Optional[MiniGame] = None
        self.toast: str = ""
        self.toast_until: float = 0.0

        self._fd: Optional[int] = None
        self._last_sim_s: float = time.monotonic()
        self._last_thought_at: float = time.monotonic()
        self._last_save_at: float = time.monotonic()
        self._last_draw_meta: Optional[Tuple[int, int, str, str, bool]] = None

        # Startup greeting / welcome-back flow
        if self.state.deprecated:
            self.scene = "deprecated"
        elif self.state.last_offline_summary is not None:
            self.scene = "welcome"
            if self.state.asleep:
                self.behavior.emit("nap_start")
            elif self.state.last_offline_summary.slept_seconds >= 600:
                self.behavior.emit("wake")
            else:
                self.behavior.emit("greet")
        elif self.state.sitter_active:
            self.behavior.emit("sitter")
        elif self.state.asleep:
            self.behavior.emit("nap_start")
        elif self.state.pending_reaction:
            ev = self.state.pending_reaction
            self.state.pending_reaction = None
            self.behavior.emit(ev)
        else:
            self.behavior.emit("greet")

    def _flush_stdin(self) -> None:
        if IS_WINDOWS:
            _drain_windows_input()
            return
        if self._fd is not None:
            try:
                termios.tcflush(self._fd, termios.TCIFLUSH)
            except termios.error:
                pass

    def _set_scene(self, new_scene: str) -> None:
        self.scene = new_scene
        self._flush_stdin()

    def _show_toast(self, text: str, duration: float = 3.5) -> None:
        self.toast = text
        self.toast_until = time.monotonic() + duration

    def _start_minigame(self, game_cls: type[MiniGame]) -> None:
        if self.state.asleep:
            self._show_toast("Zzz… Clawd is asleep.")
            self._set_scene("main")
            return
        if self.state.is_working:
            self._show_toast("Busy finishing a work shift!")
            self._set_scene("main")
            return
        if self.state.energy < 15:
            self.state.thought = "too tired to play!"
            self.behavior.emit("tired_block")
            self._show_toast("Too tired! Need energy >= 15.")
            self._set_scene("main")
            return
        if self.state.sick:
            self.state.thought = "too sick to play!"
            self.behavior.emit("tired_block")
            self._show_toast("Too sick! Give [H] medicine first.")
            self._set_scene("main")
            return

        # Spoil check if answering a fake call with play
        if self.state.pending_call and self.state.pending_call.get("fake"):
            self.state.discipline = _clamp(self.state.discipline - 5)
            self.state.pending_call = None
            self.state.log("Spoiled during a fake call (-5 discipline)")
        elif self.state.pending_call and self.state.pending_call.get("kind") == "happiness":
            self.state.bond = _clamp(self.state.bond + 2)
            self.state.pending_call = None

        self.state.energy = _clamp(self.state.energy - 10)
        self.state.hunger = _clamp(self.state.hunger - 5)
        self.active_game = game_cls(self.state, self.behavior)
        self._set_scene("minigame")

    def handle_keys(self, keys: List[str], ts: Optional[float] = None) -> None:
        """Process drained keys for one frame with anti-mash collapsing."""
        if not keys:
            return
        now = time.monotonic() if ts is None else ts

        # Mini-game gets every timestamped key (for Ship It! / Hula Hop responsiveness)
        if self.scene == "minigame" and self.active_game is not None:
            for k in keys:
                if k == "ctrl_c":
                    self.running = False
                    return
                self.active_game.handle_key(k, now)
                if self.active_game.done:
                    break
            return

        # Reset typing confirmation accepts character stream
        if self.scene == "reset_confirm":
            for k in keys:
                if k == "ctrl_c":
                    self.running = False
                    return
                if k == "escape":
                    self.reset_buf = ""
                    self._set_scene("main")
                    return
                if k == "backspace":
                    self.reset_buf = self.reset_buf[:-1]
                elif k == "enter":
                    if self.reset_buf.strip().upper() == "RESET":
                        self._hard_reset()
                    else:
                        self._show_toast("Reset cancelled.")
                    self.reset_buf = ""
                    self._set_scene("main")
                    return
                elif len(k) == 1 and k.isalpha() and len(self.reset_buf) < 10:
                    self.reset_buf += k.upper()
            return

        # All other scenes: anti-mash collapse to FIRST key only!
        key = keys[0]
        if key == "ctrl_c":
            self.running = False
            return

        if self.scene == "welcome":
            self.state.last_offline_summary = None
            self._set_scene("main")
            return

        if self.scene == "deprecated":
            if key.lower() == "n" or key == "enter":
                ev = self.state.start_new_generation()
                self.behavior.emit(ev)
                save_state(self.state, self.state_path)
                self._set_scene("main")
            elif key.lower() == "q":
                self.running = False
            return

        if self.scene == "info":
            if key in ("escape", "i", "I", "q", "Q"):
                self._set_scene("main")
            elif key == "right":
                self.info_page = (self.info_page + 1) % 3
            elif key == "left":
                self.info_page = (self.info_page - 1) % 3
            return

        if self.scene == "help":
            self._set_scene("main")
            return

        if self.state.sitter_active:
            if key.lower() == "q":
                self.running = False
                return
            ev, msg = self.state.toggle_sitter()
            self.behavior.emit(ev)
            self._show_toast(msg)
            save_state(self.state, self.state_path)
            return

        if self.scene == "feed_menu":
            if key == "escape":
                self._set_scene("main")
            elif key == "1":
                ev, msg = self.state.feed_meal()
                if ev:
                    self.behavior.emit(ev)
                self._show_toast(msg)
                self._set_scene("main")
                save_state(self.state, self.state_path)
            elif key == "2":
                ev, msg = self.state.feed_snack()
                if ev:
                    self.behavior.emit(ev)
                self._show_toast(msg)
                self._set_scene("main")
                save_state(self.state, self.state_path)
            return

        if self.scene == "play_menu":
            if key == "escape":
                self._set_scene("main")
            elif key == "1":
                self._start_minigame(WhichWayGame)
            elif key == "2":
                self._start_minigame(ShipItGame)
            elif key == "3":
                self._start_minigame(HulaHopGame)
            elif key == "4":
                ev, msg = self.state.exercise()
                if ev:
                    self.behavior.emit(ev)
                self._show_toast(msg)
                self._set_scene("main")
                save_state(self.state, self.state_path)
            return

        if self.scene == "shop_menu":
            if key == "escape":
                self._set_scene("main")
            elif key in ("1", "2", "3"):
                item_key = {"1": "coffee", "2": "soccer", "3": "book"}[key]
                ev, msg = self.state.buy_item(item_key)
                if ev:
                    self.behavior.emit(ev)
                self._show_toast(msg)
                self._set_scene("main")
                save_state(self.state, self.state_path)
            return

        # ── Main screen ──────────────────────────────────────────────────
        low = key.lower()

        # Non-care utility keys are always allowed even while busy
        if low == "q":
            self.running = False
            return
        if low == "i":
            self.info_page = 0
            self._set_scene("info")
            return
        if low == "?":
            self._set_scene("help")
            return
        if low == "m":
            self.mode = "compact" if self.mode == "hd" else "hd"
            self.state.settings["mode"] = self.mode
            self._show_toast(f"Display mode: {self.mode.upper()}")
            save_state(self.state, self.state_path)
            return
        if key == "!":
            enabled = not bool(self.state.settings.get("bell", False))
            self.state.settings["bell"] = enabled
            self._show_toast(f"Alert bell: {'ON' if enabled else 'OFF'}")
            save_state(self.state, self.state_path)
            return
        if low == "z":
            ev, msg = self.state.toggle_sitter()
            self.behavior.emit(ev)
            self._show_toast(msg)
            save_state(self.state, self.state_path)
            return
        if low == "x":
            self.reset_buf = ""
            self._set_scene("reset_confirm")
            return

        # Action lock while a care reaction is playing
        if self.behavior.is_busy(now):
            return

        # Care keys (note: NO animation selector keys, NO Space->jump!)
        if low == "l":
            ev, msg = self.state.toggle_lights()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        elif low == "h":
            ev, msg = self.state.give_medicine()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        elif self.state.asleep:
            self._show_toast("Zzz… (only [L]ights or [H]eal while asleep)")
            return
        elif low == "f":
            self._set_scene("feed_menu")
            return
        elif low == "p":
            self._set_scene("play_menu")
            return
        elif low == "s":
            self._set_scene("shop_menu")
            return
        elif low == "w":
            ev, msg = self.state.start_work()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        elif low == "c":
            ev, msg = self.state.clean()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        elif low == "d":
            ev, msg = self.state.discipline_scold()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        elif low == "b":
            ev, msg = self.state.pet_clawd()
            if ev:
                self.behavior.emit(ev)
            self._show_toast(msg)
        else:
            return

        save_state(self.state, self.state_path)

    @property
    def active_event(self) -> Optional[str]:
        return active_seasonal_event(override=self.event_override)

    def _hard_reset(self) -> None:
        now = time.time()
        self.state = PetState(name="Clawd", born_at=now, last_tick=now, thought="fresh terminal, fresh Clawd!")
        self.state.settings["mode"] = self.mode
        self.state.log("Started a fresh Clawd")
        self.behavior = BehaviorEngine(event_override=self.event_override)
        self.behavior.emit("greet")
        save_state(self.state, self.state_path)
        self._show_toast("Clawd reset to Generation 1.")

    def _render_info_overlay(self) -> List[str]:
        top = f"{BORDER}╭{'─' * ENCLOSURE_INNER}╮{RESET}"
        mid = f"{BORDER}├{'─' * ENCLOSURE_INNER}┤{RESET}"
        bot = f"{BORDER}╰{'─' * ENCLOSURE_INNER}╯{RESET}"

        titles = ["1/3 Stats & Traits", "2/3 Care Journal", "3/3 Hall of Fame"]
        hdr = f" {BOLD}{BODY_COL}{titles[self.info_page]}{RESET}"
        rows: List[str] = [top, _box_row(hdr), mid]

        body: List[str] = []
        if self.info_page == 0:
            traits_str = ", ".join(self.state.traits) if self.state.traits else "none yet"
            overflow = f" {RED}OVERFLOW!{RESET}" if self.state.context_overflow else ""
            body = [
                f" Name:       {WHITE}{self.state.name}{RESET} (Gen {self.state.generation})",
                f" Stage:      {WHITE}{self.state.stage.title()}{RESET} \"{self.state.title}\"",
                f" Age:        {WHITE}{_format_age(self.state.age_seconds)}{RESET}  Lv.{self.state.xp_level} ({self.state.xp} XP)",
                f" Mood:       {WHITE}{self.state.mood}{RESET}",
                f" Bond:       {WHITE}{int(round(self.state.bond))}/100{RESET}",
                f" Discipline: {WHITE}{int(round(self.state.discipline))}/100{RESET}",
                f" Context:    {WHITE}{self.state.weight_tokens // 1000}k / {self.state.weight_cap // 1000}k{RESET}{overflow}",
                f" Credits:    {YELLOW}¢{self.state.credits}{RESET}  (Work +{min(10, max(0, self.state.xp_level - 1))}¢)",
                f" Mistakes:   {self.state.care_mistakes}  Late nights: {self.state.late_nights}",
                f" Traits:     {ACCENT_COL}{traits_str}{RESET}",
                f" Effect:     {MUTED}{self.state.trait_summary()}{RESET}",
                f" Bell:       {WHITE}{'ON' if self.state.settings.get('bell') else 'OFF'}{RESET}  Anim: {MUTED}{self.behavior.current_anim().label}{RESET}",
            ]
        elif self.info_page == 1:
            entries = self.state.journal[-12:]
            if not entries:
                body = [f" {MUTED}No journal entries yet.{RESET}"]
            else:
                for e in reversed(entries):
                    dt = datetime.datetime.fromtimestamp(e["t"]).strftime("%H:%M")
                    msg = str(e["msg"])[: ENCLOSURE_INNER - 8]
                    body.append(f" {MUTED}{dt}{RESET} {msg}")
        else:
            hof = self.state.hall_of_fame[-10:]
            if not hof:
                body = [f" {MUTED}No retired generations yet.{RESET}"]
            else:
                for h in reversed(hof):
                    line = f" v{h['generation']} {h['name']} · {h['title']} ({_format_age(h['age_s'])})"
                    body.append(line[:ENCLOSURE_INNER])

        while len(body) < 15:
            body.append("")
        for b in body[:15]:
            rows.append(_box_row(b))

        rows.append(mid)
        rows.append(_box_row(f" {MUTED}[←]/[→] Page   [Esc]/[I] Close{RESET}"))
        rows.append(bot)
        return rows

    def _render_help_overlay(self) -> List[str]:
        top = f"{BORDER}╭{'─' * ENCLOSURE_INNER}╮{RESET}"
        mid = f"{BORDER}├{'─' * ENCLOSURE_INNER}┤{RESET}"
        bot = f"{BORDER}╰{'─' * ENCLOSURE_INNER}╯{RESET}"
        lines = [
            f" {BOLD}{BODY_COL}Clawd Pet Guide{RESET}",
            f" {WHITE}[F] Feed:{RESET} Meal (free) or Snack (¢5)",
            f" {WHITE}[P] Play:{RESET} 3 mini-games + Exercise",
            f" {WHITE}[W] Work:{RESET} 45s shift earns Credits (¢)",
            f" {WHITE}[S] Shop:{RESET} Spend ¢ on Coffee, Soccer, Book",
            f" {WHITE}[C] Clean:{RESET} Scrub ~ bugs off the floor",
            f" {WHITE}[L] Lights:{RESET} Turn off at bedtime / naps",
            f" {WHITE}[H] Heal:{RESET} Cure sickness (90s cooldown)",
            f" {WHITE}[B] Pet:{RESET} Boosts Bond (up to 5x/hour)",
            f" {WHITE}[D] Scold:{RESET} Use ONLY on fake CALLs!",
            f"   {MUTED}Scolding a real need hurts Bond.{RESET}",
            f" {WHITE}[Z] Sitter:{RESET} Pauses aging & decay",
            f" {WHITE}[I] Info:{RESET} Stats, Journal, Hall of Fame",
            f" {WHITE}[M] Mode:{RESET} Toggle HD / Compact view",
            f" {WHITE}[!] Bell:{RESET} Toggle terminal alert bell",
            f" {MUTED}Animations are 100% organic to Clawd.{RESET}",
        ]
        rows = [top, _box_row(lines[0]), mid]
        for line in lines[1:]:
            rows.append(_box_row(line))
        rows.append(mid)
        rows.append(_box_row(f" {MUTED}Press any key to return{RESET}"))
        rows.append(bot)
        return rows

    def render_lines(self) -> List[str]:
        if self.scene == "info":
            return self._render_info_overlay()
        if self.scene == "help":
            return self._render_help_overlay()

        now_wall = time.time()
        now_mono = time.monotonic()
        dt = datetime.datetime.fromtimestamp(now_wall)
        in_bed, _ = self.state.schedule_window(now_wall)
        clock_icon = "☾" if (in_bed or self.state.lights_off) else "☀"
        clock_str = f"{clock_icon} {dt.strftime('%H:%M')}"

        border_col = RED if self.state.is_critical else BORDER
        top = f"{border_col}╭{'─' * ENCLOSURE_INNER}╮{RESET}"
        mid = f"{border_col}├{'─' * ENCLOSURE_INNER}┤{RESET}"
        bot = f"{border_col}╰{'─' * ENCLOSURE_INNER}╯{RESET}"

        # Row 1 header
        if self.state.is_critical:
            rem = max(0, int(self.state.critical_window_s - (now_wall - (self.state.critical_since or now_wall))))
            left_hdr = f" {RED}{BOLD}CRITICAL {rem // 60:02d}:{rem % 60:02d}{RESET}"
            right_hdr = f"{RED}DOSE {self.state.doses_given}/3{RESET} "
        else:
            title_bit = f'{self.state.stage.title()} "{self.state.title}"'
            left_plain = f" {self.state.name} · {title_bit}"
            max_left = ENCLOSURE_INNER - 14
            if len(left_plain) > max_left:
                left_plain = left_plain[: max_left - 1] + "…"
            left_hdr = f"{BOLD}{BODY_COL}{left_plain}{RESET}"

            alert = ""
            if self.state.pending_call is not None:
                blink_on = int(now_mono * 2) % 2 == 0
                alert = f" {YELLOW}{BOLD}(!){RESET}" if blink_on else "    "
            right_hdr = f"{MUTED}{clock_str}{RESET}{alert} "

        gap1 = max(1, ENCLOSURE_INNER - len(_strip_ansi(left_hdr)) - len(_strip_ansi(right_hdr)))
        hdr1 = f"{border_col}│{RESET}{left_hdr}{' ' * gap1}{right_hdr}{border_col}│{RESET}"

        # Row 2 subheader
        age_str = _format_age(self.state.age_seconds)
        ctx_k = self.state.weight_tokens // 1000
        ctx_col = RED if self.state.context_overflow else WHITE
        left2 = f" {MUTED}Age {age_str} · Gen {self.state.generation} · {ctx_col}{ctx_k}k ctx{MUTED} · {YELLOW}¢{self.state.credits}{RESET}"
        badge = ""
        if self.state.sitter_active:
            badge = f"{CYAN}SITTER{RESET} "
        elif self.state.is_working:
            left_s = max(0, int((self.state.work_until or now_wall) - now_wall))
            badge = f"{CYAN}WORK {left_s}s{RESET} "
        elif self.state.pending_call is not None:
            b = CALL_BADGE.get(self.state.pending_call.get("kind", ""), "CALL")
            badge = f"{YELLOW}{BOLD}{b}{RESET} "
        elif self.state.lights_off:
            badge = f"{MUTED}DARK{RESET} "
        elif self.active_event == "christmas":
            badge = f"{CYAN}XMAS{RESET} "
        badge_vis = len(_strip_ansi(badge))
        max_left2 = ENCLOSURE_INNER - badge_vis - (1 if badge_vis else 0)
        if len(_strip_ansi(left2)) > max_left2:
            left2 = f" {MUTED}{age_str} · G{self.state.generation} · {ctx_col}{ctx_k}k{MUTED} · {YELLOW}¢{self.state.credits}{RESET}"
        if len(_strip_ansi(left2)) > max_left2:
            left2 = _truncate_ansi(left2, max(0, max_left2))
        gap2 = max(0, ENCLOSURE_INNER - len(_strip_ansi(left2)) - badge_vis)
        hdr2 = f"{border_col}│{RESET}{left2}{' ' * gap2}{badge}{border_col}│{RESET}"

        # Enclosure
        dim_sprite = self.state.sick or self.state.lights_off
        enclosure_rows: List[str] = []
        snow_active = self.active_event == "christmas" and self.scene != "minigame" and not self.state.is_critical

        if self.mode == "hd":
            px, frame_idx, clip = self.behavior.current_hd_frame(now_mono)
            if px is not None:
                pix_rows = px.render_frame(
                    frame_idx,
                    dim=dim_sprite,
                    target_w=ENCLOSURE_INNER,
                    target_h_rows=HD_STAGE_ROWS,
                    flip=clip.flip,
                    x_offset=self.behavior.x_offset if self.scene != "minigame" else 0,
                )
            else:
                pix_rows = [" " * ENCLOSURE_INNER] * HD_STAGE_ROWS

            # Optional prop overlay in top-right of enclosure (e.g. food prop or BUG[K])
            if clip.prop:
                p_txt = f"{YELLOW}{BOLD}{clip.prop}{RESET}"
                p_vis = len(clip.prop)
                pix_rows[1] = (" " * max(1, ENCLOSURE_INNER - p_vis - 2)) + p_txt + "  "

            if snow_active:
                pix_rows = _overlay_snow(pix_rows, int(now_mono * 4), ENCLOSURE_INNER, dim=dim_sprite)

            for row in pix_rows:
                enclosure_rows.append(f"{border_col}│{RESET}{row}{border_col}│{RESET}")
        else:
            pose, clip = self.behavior.current_compact_pose(now_mono)
            meta = ANIM_CATALOG.get(clip.anim_id)
            prop = clip.prop or (meta.compact_prop if meta else "")
            particle = prop or pose.particle

            pos_x = max(2, min(ENCLOSURE_INNER - 11, (ENCLOSURE_INNER - 9) // 2 + self.behavior.x_offset))
            if pose.sag:
                pos_x = max(1, pos_x - 1)
            if particle:
                p_left = max(1, min(ENCLOSURE_INNER - len(particle) - 1, pos_x + 8))
                p_str = (" " * p_left) + particle + (" " * (ENCLOSURE_INNER - p_left - len(particle)))
                enclosure_rows.append(_box_row(f"{ACCENT_COL}{p_str}{RESET}", border_col))
            else:
                enclosure_rows.append(_box_row("", border_col))

            sprite_rows = render_pose(pose, color=True, dim=dim_sprite)
            left_pad = pos_x
            right_pad = max(0, ENCLOSURE_INNER - left_pad - 9)
            for srow in sprite_rows:
                enclosure_rows.append(f"{border_col}│{RESET}{' ' * left_pad}{srow}{' ' * right_pad}{border_col}│{RESET}")

        # Ground floor with ~ mess bugs
        if self.state.messes > 0:
            bugs_plain = "  ".join("~" for _ in range(self.state.messes))
            pad_l = max(1, ENCLOSURE_INNER - len(bugs_plain) - 2)
            ground = f"{border_col}{'▁' * pad_l}{RESET} {YELLOW}{bugs_plain}{RESET} "
        else:
            ground = f"{border_col}{'▁' * ENCLOSURE_INNER}{RESET}"
        ground_row = f"{border_col}│{RESET}{ground}{border_col}│{RESET}"

        # Compact 2-column vitals + thought/toast line
        ful_s, ful_v = _mini_bar("FUL", self.state.hunger)
        hap_s, _ = _mini_bar("HAP", self.state.happiness)
        nrg_s, nrg_v = _mini_bar("NRG", self.state.energy)
        hyg_s, _ = _mini_bar("HYG", self.state.hygiene)
        hp_s, hp_v = _mini_bar("HP", self.state.health)
        dsc_s, _ = _mini_bar("DSC", self.state.discipline)

        col2_start = 23
        v_row1 = f" {ful_s}{' ' * (col2_start - 1 - ful_v)}{hap_s}"
        v_row2 = f" {nrg_s}{' ' * (col2_start - 1 - nrg_v)}{hyg_s}"
        v_row3 = f" {hp_s}{' ' * (col2_start - 1 - hp_v)}{dsc_s}"

        if self.scene == "welcome" and self.state.last_offline_summary is not None:
            msg_line = f" {CYAN}{self.state.last_offline_summary.format_line()[:ENCLOSURE_INNER - 2]}{RESET}"
        elif now_mono < self.toast_until and self.toast:
            msg_line = f" {YELLOW}{self.toast[:ENCLOSURE_INNER - 2]}{RESET}"
        else:
            q = f'"{self.state.thought}"'
            msg_line = f" {MUTED}{q[:ENCLOSURE_INNER - 2]}{RESET}"

        # Bottom 3 rows (contextual)
        if self.scene == "minigame" and self.active_game is not None:
            hud = self.active_game.hud_lines(ENCLOSURE_INNER)
            bottom_rows = [
                _box_row(f"{CYAN}{hud[0]}{RESET}", border_col),
                _box_row(f"{WHITE}{hud[1]}{RESET}", border_col),
                _box_row(f"{MUTED}{hud[2]}{RESET}", border_col),
            ]
        elif self.scene == "feed_menu":
            bottom_rows = [
                _box_row(f" {BOLD}{WHITE}Feed Clawd:{RESET}", border_col),
                _box_row(f" {WHITE}[1] Meal{RESET} (free, +30 FUL)  {WHITE}[2] Snack{RESET} (¢5)", border_col),
                _box_row(f" {MUTED}[Esc] Back{RESET}", border_col),
            ]
        elif self.scene == "play_menu":
            bottom_rows = [
                _box_row(f" {BOLD}{WHITE}Play (-10 NRG, -5 FUL):{RESET}", border_col),
                _box_row(f" {WHITE}[1] Which Way?  [2] Ship It!{RESET}", border_col),
                _box_row(f" {WHITE}[3] Hula Hop    [4] Exercise{RESET}  {MUTED}[Esc]{RESET}", border_col),
            ]
        elif self.scene == "shop_menu":
            bottom_rows = [
                _box_row(f" {BOLD}{WHITE}Shop (Balance: {YELLOW}¢{self.state.credits}{WHITE}):{RESET}", border_col),
                _box_row(f" {WHITE}[1] Coffee{RESET} ¢10  {WHITE}[2] Soccer{RESET} ¢15", border_col),
                _box_row(f" {WHITE}[3] Tech Book{RESET} ¢20           {MUTED}[Esc]{RESET}", border_col),
            ]
        elif self.scene == "reset_confirm":
            bottom_rows = [
                _box_row(f" {RED}{BOLD}Type RESET to wipe Clawd forever:{RESET}", border_col),
                _box_row(f" > {WHITE}{self.reset_buf}_{RESET}", border_col),
                _box_row(f" {MUTED}[Enter] Confirm   [Esc] Cancel{RESET}", border_col),
            ]
        elif self.scene == "welcome":
            bottom_rows = [
                _box_row(f" {BOLD}{WHITE}Welcome back!{RESET}", border_col),
                _box_row(f" {MUTED}Your pet continued living while away.{RESET}", border_col),
                _box_row(f" {ACCENT_COL}Press any key to continue{RESET}", border_col),
            ]
        elif self.scene == "deprecated":
            bottom_rows = [
                _box_row(f" {MUTED}{self.state.name} v{self.state.generation} has been gracefully deprecated.{RESET}", border_col),
                _box_row(f" {MUTED}Recorded in Hall of Fame (Gen {self.state.generation}).{RESET}", border_col),
                _box_row(f" {ACCENT_COL}[N] Start New Generation   [Q] Quit{RESET}", border_col),
            ]
        elif self.state.sitter_active:
            bottom_rows = [
                _box_row(f" {CYAN}{BOLD}Sitter is watching Clawd{RESET}", border_col),
                _box_row(f" {MUTED}Aging and decay are paused.{RESET}", border_col),
                _box_row(f" {MUTED}Press any key to resume · [Q] Quit{RESET}", border_col),
            ]
        else:
            bottom_rows = [
                _box_row(f" {MUTED}[F]eed [P]lay [W]ork [C]lean [L]ights{RESET}", border_col),
                _box_row(f" {MUTED}[H]eal [D]iscipline [B]Pet [I]nfo [?]Help{RESET}", border_col),
                _box_row(f" {MUTED}[Z]Sitter [S]hop [M]ode [X]Reset [Q]uit{RESET}", border_col),
            ]

        return [
            top,
            hdr1,
            hdr2,
            mid,
            *enclosure_rows,
            ground_row,
            _box_row(v_row1, border_col),
            _box_row(v_row2, border_col),
            _box_row(v_row3, border_col),
            _box_row(msg_line, border_col),
            mid,
            *bottom_rows,
            bot,
        ]

    def _render_too_small(self, cols: int, rows: int, need_h: int) -> List[str]:
        hint = "Press [M] for compact or [Q] to quit." if self.mode == "hd" else "Resize terminal or press [Q] to quit."
        raw_lines = [
            f"Terminal too small ({cols}x{rows}).",
            f"Need at least {BOX_WIDTH}x{need_h}.",
            hint,
        ]
        return [line[: max(1, cols)] for line in raw_lines[: max(1, rows)]]

    def _draw(self) -> None:
        cols, rows = shutil.get_terminal_size(fallback=(80, 32))
        lines = self.render_lines()
        need_h = len(lines)
        too_small = cols < BOX_WIDTH or rows < need_h
        if too_small:
            lines = self._render_too_small(cols, rows, need_h)
            top_margin = max(0, (rows - len(lines)) // 2)
            left_margin = 0
        else:
            top_margin = max(0, (rows - len(lines)) // 2)
            left_margin = max(0, (cols - BOX_WIDTH) // 2)
        pad = " " * left_margin

        draw_meta = (cols, rows, self.scene, self.mode, too_small)
        clear_seq = "\x1b[2J" if draw_meta != self._last_draw_meta else ""
        self._last_draw_meta = draw_meta

        buf = ["\x1b[?2026h\x1b[H", clear_seq]
        if self._pending_bell:
            buf.append("\a")
            self._pending_bell = False
        if top_margin:
            buf.append("\x1b[K\r\n" * top_margin)
        buf.append("\r\n".join(f"{pad}{line}\x1b[K" for line in lines))
        buf.append("\x1b[J\x1b[?2026l")
        sys.stdout.write("".join(buf))
        sys.stdout.flush()

    def _drain_input(self, fd: Optional[int]) -> List[str]:
        """Non-blocking drain of all queued input bytes in the current frame."""
        if IS_WINDOWS:
            return _drain_windows_input()
        assert fd is not None
        chunks: List[bytes] = []
        while True:
            rlist, _, _ = select.select([fd], [], [], 0.0)
            if not rlist:
                break
            chunk = os.read(fd, 1024)
            if not chunk:
                break
            chunks.append(chunk)
        if not chunks:
            return []
        return _parse_keys(b"".join(chunks))

    def step_frame(self, now_mono: Optional[float] = None) -> None:
        """Advance simulation (1 Hz), mini-games, and organic behavior engine."""
        t = time.monotonic() if now_mono is None else now_mono

        if t - self._last_sim_s >= 1.0:
            self._last_sim_s = t
            self.state.tick()
            if self.state.deprecated and self.scene != "deprecated":
                self._set_scene("deprecated")

        self._poll_mcp_inbox(t)

        if self.scene == "minigame" and self.active_game is not None:
            self.active_game.update(t)
            if self.active_game.done:
                res = self.active_game.result
                self.active_game = None
                self._set_scene("main")
                if res is not None:
                    self.behavior.emit(res.end_event, now=t)
                    self._show_toast(res.summary, duration=4.0)
                    save_state(self.state, self.state_path)

        if t - self._last_thought_at >= 10.0:
            self._last_thought_at = t
            self.state.refresh_thought(event=self.active_event)

        self.behavior.update(self.state, now=t)

        call = self.state.pending_call
        call_since = float(call["since"]) if call and "since" in call else None
        if call_since is not None and call_since != self._last_bell_call_since:
            self._last_bell_call_since = call_since
            if self.state.settings.get("bell"):
                self._pending_bell = True
        elif call_since is None:
            self._last_bell_call_since = None

        if t - self._last_save_at >= 15.0:
            self._last_save_at = t
            save_state(self.state, self.state_path)

    def _poll_mcp_inbox(self, now_mono: float) -> None:
        """Process any care or hook requests sent by an MCP server while this TUI is live."""
        if now_mono - getattr(self, "_last_inbox_poll", 0.0) < 0.15:
            return
        self._last_inbox_poll = now_mono
        from .mcp import execute_request_on_state, inbox_dir_for

        inbox = inbox_dir_for(self.state_path)
        if not inbox.exists():
            return
        for req_path in sorted(inbox.glob("*.req.json")):
            req_id = req_path.name[: -len(".req.json")]
            res_path = inbox / f"{req_id}.res.json"
            tmp_path = inbox / f".{req_id}.res.tmp"
            try:
                payload = json.loads(req_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                req_path.unlink(missing_ok=True)
                continue
            try:
                req_path.unlink(missing_ok=True)
            except OSError:
                pass
            result = execute_request_on_state(self.state, payload)
            if result.get("ok"):
                ev = result.get("event")
                msg = str(result.get("message", ""))
                if ev and self.scene != "minigame":
                    self.behavior.emit(str(ev), now=now_mono)
                if msg:
                    self._show_toast(msg, duration=3.5)
                if self.state.pending_reaction:
                    self.state.pending_reaction = ""
                save_state(self.state, self.state_path)
            try:
                tmp_path.write_text(json.dumps(result), encoding="utf-8")
                tmp_path.replace(res_path)
            except OSError:
                pass

    def run(self) -> None:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise RuntimeError("clawd-pet interactive mode requires a TTY (use --poses or python3 -m clawd_pet.gallery).")

        lock = StateLock(self.state_path or get_state_path())
        lock.acquire()

        fd: Optional[int] = None
        old_settings = None
        old_vt_mode: Optional[int] = None

        if IS_WINDOWS:
            old_vt_mode = _enable_windows_vt_mode()
        else:
            fd = sys.stdin.fileno()
            self._fd = fd
            old_settings = termios.tcgetattr(fd)

        def _stop(_signum: int, _frame: object) -> None:
            self.running = False

        prev_int = signal.signal(signal.SIGINT, _stop)
        prev_term = signal.signal(signal.SIGTERM, _stop)

        try:
            if not IS_WINDOWS and fd is not None:
                tty.setraw(fd)
            sys.stdout.write("\x1b[?1049h\x1b[?25l")
            sys.stdout.flush()

            while self.running:
                frame_start = time.monotonic()

                # Drain and debounce all buffered keypresses
                keys = self._drain_input(fd)
                if keys:
                    self.handle_keys(keys, ts=frame_start)
                    if not self.running:
                        break

                self.step_frame(frame_start)
                self._draw()

                # Fixed 15 FPS pacing; wake early if input arrives (POSIX)
                elapsed = time.monotonic() - frame_start
                sleep_s = max(0.005, FRAME_DT - elapsed)
                if IS_WINDOWS:
                    time.sleep(sleep_s)
                else:
                    assert fd is not None
                    select.select([fd], [], [], sleep_s)
        finally:
            save_state(self.state, self.state_path)
            lock.release()
            self._fd = None
            if IS_WINDOWS:
                _restore_windows_vt_mode(old_vt_mode)
            elif fd is not None and old_settings is not None:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
            signal.signal(signal.SIGINT, prev_int)
            signal.signal(signal.SIGTERM, prev_term)
