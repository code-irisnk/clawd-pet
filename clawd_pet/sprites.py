"""Official Claude Code Clawd mascot geometry, poses, and compact terminal animations.

Canonical 3-row Unicode block silhouette from Claude Code (2.0.0 – 2.1.108):
    default:        ▐▛███▜▌  / ▝▜█████▛▘ /   ▘▘ ▝▝
    look-left:      ▐▜███▜▌  / ▝▜█████▛▘ /   ▘▘ ▝▝
    look-right:     ▐▛███▛▌  / ▝▜█████▛▘ /   ▘▘ ▝▝
    look-top-left:  ▐▟███▟▌  / ▝▜█████▛▘ /   ▘▘ ▝▝
    look-top-right: ▐▙███▙▌  / ▝▜█████▛▘ /   ▘▘ ▝▝
    arms-up:       ▗▟▛███▜▙▖ /  ▜█████▛  /   ▘▘ ▝▝

Expressive compact eye states (closed/drowsy/squint) draw dark glyphs directly on
a terracotta (#D97757) background so closed eyes look like thin dashes/underscores
(━ / _ / ▁) and squints/dead use bold glyphs (> <, ✖) rather than half-cell blocks.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

RGB = Tuple[int, int, int]

RESET = "\x1b[0m"

# Official Claude Code palette
CLAWD_BODY_RGB: RGB = (217, 119, 87)     # #D97757 (clawd_body)
CLAWD_SHADE_RGB: RGB = (191, 105, 77)    # #BF694D
CLAWD_EYE_BG_RGB: RGB = (20, 20, 19)     # #141413 (clawd_background)
CLAWD_EYE_FG_RGB: RGB = (26, 26, 26)     # #1A1A1A dark ink on terracotta for ─ / _ / ><
CLAWD_ACCENT_RGB: RGB = (245, 194, 168)  # warm peach highlight for UI accents


def rgb_to_256(rgb: RGB) -> int:
    """Quantize a 24-bit RGB tuple to the nearest xterm-256 palette index (16..255)."""
    r, g, b = rgb
    levels = (0, 95, 135, 175, 215, 255)

    def _nearest_idx(val: int) -> int:
        best_i = 0
        best_d = 999
        for i, lv in enumerate(levels):
            d = abs(val - lv)
            if d < best_d:
                best_d = d
                best_i = i
        return best_i

    ri, gi, bi = _nearest_idx(r), _nearest_idx(g), _nearest_idx(b)
    cube_idx = 16 + 36 * ri + 6 * gi + bi
    cr, cg, cb = levels[ri], levels[gi], levels[bi]
    cube_dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2

    gray_avg = (r + g + b) / 3.0
    gray_step = max(0, min(23, int(round((gray_avg - 8.0) / 10.0))))
    gv = 8 + gray_step * 10
    gray_dist = (r - gv) ** 2 + (g - gv) ** 2 + (b - gv) ** 2

    return (232 + gray_step) if gray_dist < cube_dist else cube_idx


def detect_color_mode() -> str:
    """Detect terminal color capability: 'none', '256', or 'truecolor'."""
    if os.environ.get("NO_COLOR"):
        return "none"
    override = (os.environ.get("CLAWD_PET_COLOR") or "").strip().lower()
    if override in ("none", "256", "truecolor"):
        return override
    term = (os.environ.get("TERM") or "").lower()
    if term == "dumb":
        return "none"
    colorterm = (os.environ.get("COLORTERM") or "").lower()
    if "truecolor" in colorterm or "24bit" in colorterm:
        return "truecolor"
    term_prog = (os.environ.get("TERM_PROGRAM") or "").lower()
    if os.environ.get("WT_SESSION") or term_prog in ("iterm.app", "wezterm", "vscode", "ghostty", "kitty", "alacritty"):
        return "truecolor"
    if any(tok in term for tok in ("direct", "kitty", "ghostty", "alacritty", "wezterm")):
        return "truecolor"
    if "256color" in term:
        return "256"
    return "truecolor"


def fg(rgb: RGB, color_mode: Optional[str] = None) -> str:
    mode = detect_color_mode() if color_mode is None else color_mode
    if mode == "none":
        return ""
    if mode == "256":
        return f"\x1b[38;5;{rgb_to_256(rgb)}m"
    return f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def bg(rgb: RGB, color_mode: Optional[str] = None) -> str:
    mode = detect_color_mode() if color_mode is None else color_mode
    if mode == "none":
        return ""
    if mode == "256":
        return f"\x1b[48;5;{rgb_to_256(rgb)}m"
    return f"\x1b[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def _dim_rgb(rgb: RGB, factor: float = 0.65) -> RGB:
    return (int(rgb[0] * factor), int(rgb[1] * factor), int(rgb[2] * factor))


def _closed_eye_glyph() -> str:
    """Use ━ normally, falling back to ASCII _ in CJK locales where box lines can be wide."""
    lang = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower()
    if any(code in lang for code in ("ja", "zh", "ko")):
        return "_"
    return "━"


@dataclass(frozen=True)
class Pose:
    """Single compact terminal pose rendered into a fixed 4-row x 9-col canvas."""

    eyes: str = "normal"       # normal, left, right, top_left, top_right, half_lid, low_lid, closed, squint, dead
    left_arm: str = "mid"      # mid (▝ on row 2), up (▗▟ on row 1)
    right_arm: str = "mid"     # mid (▘ on row 2), up (▙▖ on row 1)
    feet: str = "stand"        # stand, walk_a, walk_b
    jump: bool = False         # lifts Clawd up 1 row off the ground
    sag: bool = False          # subtle 1-col horizontal/slump cue during sleepy/sad
    dx: int = 0                # small horizontal step (-1, 0, +1)
    particle: str = ""         # optional floating particle
    duration: float = 0.18     # seconds for this frame


# Each entry: (5-char core, eye_mode, eye_indices)
#   eye_mode == "cutout": terracotta fg on dark eye bg (official quadrant cutouts ▛/▜/▟/▙)
#   eye_mode == "ink":    dark ink fg on terracotta bg (thin closed ─/▁/▄ or >< squint)
def _eye_spec(eyes: str) -> Tuple[str, str, Tuple[int, ...]]:
    closed_ch = _closed_eye_glyph()
    specs: Dict[str, Tuple[str, str, Tuple[int, ...]]] = {
        "normal":    ("▛███▜", "cutout", (0, 4)),
        "left":      ("▜███▜", "cutout", (0, 4)),
        "right":     ("▛███▛", "cutout", (0, 4)),
        "top_left":  ("▟███▟", "cutout", (0, 4)),
        "top_right": ("▙███▙", "cutout", (0, 4)),
        "half_lid":  ("▄███▄", "ink",    (0, 4)),
        "low_lid":   ("▁███▁", "ink",    (0, 4)),
        "closed":    (f"{closed_ch}███{closed_ch}", "ink", (0, 4)),
        "blink":     (f"{closed_ch}███{closed_ch}", "ink", (0, 4)),
        "sleepy":    ("▁███▁", "ink",    (0, 4)),
        "squint":    (">███<", "ink",    (0, 4)),
        "dead":      ("✖███✖", "ink",    (0, 4)),
    }
    return specs.get(eyes, specs["normal"])


def _colorize_head(
    left_ch: str,
    core: str,
    eye_mode: str,
    eye_indices: Tuple[int, ...],
    right_ch: str,
    dim: bool = False,
    left_edge: str = "▐",
    right_edge: str = "▌",
) -> str:
    body = _dim_rgb(CLAWD_BODY_RGB) if dim else CLAWD_BODY_RGB
    parts = [fg(body), left_ch, left_edge]
    for i, ch in enumerate(core):
        if i in eye_indices:
            if eye_mode == "ink":
                parts.append(f"\x1b[1m{bg(body)}{fg(CLAWD_EYE_FG_RGB)}{ch}{RESET}")
            else:
                parts.append(f"{bg(CLAWD_EYE_BG_RGB)}{fg(body)}{ch}{RESET}")
        else:
            parts.append(f"{fg(body)}{ch}")
    parts.append(f"{fg(body)}{right_edge}{right_ch}{RESET}")
    return "".join(parts)


def render_pose(
    pose: Pose,
    color: bool = True,
    dim: bool = False,
) -> List[str]:
    """Render a Pose into exactly 4 lines of 9 display columns (ANSI-colored if color=True)."""
    body_rgb = _dim_rgb(CLAWD_BODY_RGB) if dim else CLAWD_BODY_RGB
    c_body = fg(body_rgb) if color else ""
    rst = RESET if color else ""

    eye_core, eye_mode, eye_idx = _eye_spec(pose.eyes)
    h_left = "▗" if pose.left_arm == "up" else " "
    h_right = "▖" if pose.right_arm == "up" else " "
    left_edge = "▟" if pose.left_arm == "up" else "▐"
    right_edge = "▙" if pose.right_arm == "up" else "▌"

    if color:
        head_line = _colorize_head(
            h_left, eye_core, eye_mode, eye_idx, h_right, dim=dim, left_edge=left_edge, right_edge=right_edge
        )
    else:
        head_line = f"{h_left}{left_edge}{eye_core}{right_edge}{h_right}"

    # Official Claude Code arms: mid (▝/▘ on row 2) or up (▗▟/▙▖ on row 1).
    b_left = "▝" if pose.left_arm == "mid" else " "
    b_right = "▘" if pose.right_arm == "mid" else " "
    body_line = f"{c_body}{b_left}▜█████▛{b_right}{rst}"

    # Feet stay strictly under solid body cols 2..6.
    feet_map = {
        "stand":  "  ▘▘ ▝▝  ",
        "walk_a": "  ▘ ▘ ▝  ",
        "walk_b": "   ▘ ▝▝  ",
    }
    feet_line = f"{c_body}{feet_map.get(pose.feet, feet_map['stand'])}{rst}"

    if pose.jump:
        return [
            head_line,
            body_line,
            feet_line,
            "         ",
        ]
    return [
        "         ",
        head_line,
        body_line,
        feet_line,
    ]


# Official Claude Code 2.1.108 terminal sequences (60ms base step) + compact Tamagotchi states
STEP = 0.06

ANIMATIONS: Dict[str, List[Pose]] = {
    "idle": [
        Pose(eyes="normal",    duration=STEP * 10),
        Pose(eyes="right",     duration=STEP * 5),
        Pose(eyes="left",      duration=STEP * 5),
        Pose(eyes="normal",    duration=STEP * 7),
        Pose(eyes="closed",    duration=STEP * 2),
        Pose(eyes="normal",    duration=STEP * 6),
        Pose(eyes="top_left",  duration=STEP * 4),
        Pose(eyes="top_right", duration=STEP * 4),
        Pose(eyes="normal",    duration=STEP * 7),
    ],
    "jump": [
        Pose(eyes="normal", duration=STEP * 2),
        Pose(left_arm="up", right_arm="up", jump=True, duration=STEP * 3),
        Pose(eyes="normal", duration=STEP),
        Pose(eyes="normal", duration=STEP * 2),
        Pose(left_arm="up", right_arm="up", jump=True, duration=STEP * 3),
        Pose(eyes="normal", duration=STEP * 2),
    ],
    "look": [
        Pose(eyes="left",      duration=STEP * 5),
        Pose(eyes="top_left",  duration=STEP * 4),
        Pose(eyes="top_right", duration=STEP * 4),
        Pose(eyes="right",     duration=STEP * 5),
        Pose(eyes="normal",    duration=STEP * 3),
    ],
    "think": [
        Pose(eyes="top_left",  duration=0.34, particle="?"),
        Pose(eyes="top_left",  duration=0.28, particle="·"),
        Pose(eyes="top_right", duration=0.34, particle="?"),
        Pose(eyes="normal",    duration=0.24),
    ],
    "point": [
        Pose(eyes="right", right_arm="up", duration=0.28, particle="!"),
        Pose(eyes="right", right_arm="up", duration=0.24),
        Pose(eyes="normal", duration=0.20),
    ],
    "eureka": [
        Pose(eyes="top_left", duration=0.26, particle="?"),
        Pose(eyes="top_right", duration=0.22, particle="·"),
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=0.26, particle="✦"),
        Pose(eyes="normal", left_arm="up", right_arm="up", duration=0.24, particle="!"),
        Pose(eyes="normal", duration=0.20),
    ],
    "typing": [
        Pose(eyes="normal", left_arm="up",  duration=0.14, particle="⌨"),
        Pose(eyes="normal", right_arm="up", duration=0.14, particle="·"),
        Pose(eyes="left",   left_arm="up",  duration=0.14, particle="⌨"),
        Pose(eyes="right",  right_arm="up", duration=0.14, particle="˚"),
        Pose(eyes="closed",                 duration=0.12, particle="·"),
        Pose(eyes="normal", left_arm="up",  duration=0.14, particle="⌨"),
    ],
    "arms_up": [
        Pose(left_arm="up", right_arm="up", duration=STEP * 6),
        Pose(eyes="normal", duration=STEP * 3),
    ],
    "celebrate": [
        Pose(eyes="normal", duration=STEP * 2),
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=STEP * 3, particle="✦"),
        Pose(eyes="normal", duration=STEP),
        Pose(eyes="normal", duration=STEP * 2),
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=STEP * 3, particle="✦"),
        Pose(eyes="normal", duration=STEP * 3),
    ],
    "dance": [
        Pose(eyes="squint", left_arm="up",  feet="walk_a", dx=-1, duration=0.16, particle="♪"),
        Pose(eyes="normal", right_arm="up", feet="walk_b", dx=0,  duration=0.16, particle="♫"),
        Pose(eyes="squint", right_arm="up", feet="walk_a", dx=1,  duration=0.16, particle="♪"),
        Pose(eyes="normal", left_arm="up",  feet="walk_b", dx=0,  duration=0.16, particle="♫"),
        Pose(eyes="squint", left_arm="up",  right_arm="up", jump=True, duration=0.18, particle="✦"),
    ],
    "confetti": [
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=0.18, particle="✦·"),
        Pose(eyes="normal", left_arm="up",  duration=0.14, particle="·˚"),
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=0.18, particle="˚✦"),
        Pose(eyes="normal", right_arm="up", duration=0.14, particle="·✦"),
    ],
    "wave": [
        Pose(right_arm="up",  duration=0.18),
        Pose(right_arm="mid", duration=0.14),
        Pose(right_arm="up",  duration=0.18),
        Pose(right_arm="mid", duration=0.14),
        Pose(right_arm="up",  duration=0.20),
        Pose(duration=0.16),
    ],
    "waddle": [
        Pose(eyes="right",  feet="walk_a", dx=0,  duration=0.16),
        Pose(eyes="right",  feet="walk_b", dx=1,  duration=0.16),
        Pose(eyes="right",  feet="walk_a", dx=1,  duration=0.16),
        Pose(eyes="left",   feet="walk_b", dx=0,  duration=0.16),
        Pose(eyes="left",   feet="walk_a", dx=-1, duration=0.16),
        Pose(eyes="left",   feet="walk_b", dx=-1, duration=0.16),
        Pose(eyes="normal", feet="stand",  dx=0,  duration=0.16),
    ],
    "eat": [
        Pose(eyes="normal", right_arm="up", duration=0.18, particle="◉"),
        Pose(eyes="squint", duration=0.16,  particle="nom"),
        Pose(eyes="normal", duration=0.14,  particle="·˚"),
        Pose(eyes="squint", duration=0.16,  particle="nom"),
        Pose(eyes="squint", left_arm="up", right_arm="up", jump=True, duration=0.20, particle="✦"),
    ],
    # Compact drowsy sequence: open -> half-lid -> low-lid -> closed -> closed -> low-lid
    "sleepy": [
        Pose(eyes="normal",   duration=0.36),
        Pose(eyes="half_lid", duration=0.33),
        Pose(eyes="low_lid",  duration=0.33, particle="·"),
        Pose(eyes="closed",   duration=0.40, sag=True, particle="z"),
        Pose(eyes="closed",   duration=0.40, sag=True, particle="z"),
        Pose(eyes="low_lid",  duration=0.33),
    ],
    "meditate": [
        Pose(eyes="closed", duration=0.55, particle="·"),
        Pose(eyes="closed", duration=0.55, particle="˚"),
        Pose(eyes="closed", duration=0.55, particle="✦"),
        Pose(eyes="closed", duration=0.55, particle="˚"),
    ],
    "wake": [
        Pose(eyes="closed",   duration=0.28, sag=True),
        Pose(eyes="low_lid",  duration=0.22),
        Pose(eyes="half_lid", duration=0.22),
        Pose(eyes="normal",   duration=0.20),
        Pose(eyes="squint", left_arm="up", right_arm="up", duration=0.28, particle="·˚"),
        Pose(eyes="normal",   duration=0.20),
    ],
    "facepalm": [
        Pose(eyes="half_lid", duration=0.22),
        Pose(eyes="squint", left_arm="up", duration=0.32, particle="..."),
        Pose(eyes="squint", left_arm="up", sag=True, duration=0.32, particle="ugh"),
        Pose(eyes="normal", duration=0.20),
    ],
    # Compact >< squint sequence (happy pet, snack, wince)
    "squint": [
        Pose(eyes="squint", duration=0.18),
        Pose(eyes="squint", left_arm="up", right_arm="up", duration=0.20, particle="♥"),
        Pose(eyes="squint", left_arm="up", right_arm="up", duration=0.20),
        Pose(eyes="normal", duration=0.18),
    ],
    # Fixed compact sleep: thin closed dashes ─ ─ + drifting Z's
    "sleep": [
        Pose(eyes="closed", duration=0.65, particle="z"),
        Pose(eyes="closed", duration=0.65, particle="zZ"),
        Pose(eyes="closed", duration=0.65, particle="zZz"),
        Pose(eyes="closed", duration=0.65, particle="Zz"),
    ],
    # Sad / disappointed slump
    "sad": [
        Pose(eyes="half_lid", duration=0.45),
        Pose(eyes="low_lid",  duration=0.45, sag=True, particle="..."),
        Pose(eyes="half_lid", duration=0.40),
    ],
    "sick": [
        Pose(eyes="dead",   dx=-1, duration=0.26, particle="..."),
        Pose(eyes="squint", dx=1,  duration=0.26, particle="ugh"),
        Pose(eyes="dead",   dx=0,  duration=0.30, particle="..."),
    ],
}

ANIMATION_ORDER: List[str] = list(ANIMATIONS.keys())
