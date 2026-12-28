"""Half-block Unicode truecolor renderer for ripped official Clawd pixel animations.

Never modifies ripped_animations.json; supports render-time horizontal flip and
bottom-aligned odd-height pairing so Clawd always sits flush on the ground. The official
sources disagree slightly on Clawd's color, so body and shade are unified on load.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .animations import ANIM_CATALOG, resolve_anim
from .sprites import CLAWD_BODY_RGB, CLAWD_EYE_BG_RGB, CLAWD_SHADE_RGB, RESET, RGB, bg, fg

RIPPED_JSON = Path(__file__).resolve().parent / "ripped_animations.json"

STAGE_W = 44  # columns inside the TUI enclosure

PixelGrid = List[List[Optional[RGB]]]  # rows of pixels, None = transparent

# Max RGB distance at which a source color counts as Clawd's body or shade. Known variants
# are within 13; the closest prop color (Gift's red ribbon) is 31 away.
CLAWD_COLOR_TOLERANCE = 16.0


# Prop colors that read wrong next to Clawd in a terminal, by source clip
PROP_RECOLORS: Dict[str, Dict[str, str]] = {
    "Shades": {"#3d3d3a": "#141413"},
    "Rainbow": {
        "#e40000": "#e8443c",
        "#fe8c00": "#f7962f",
        "#ffee00": "#ffd83d",
        "#018020": "#45ad4a",
        "#004cfe": "#3f82ee",
        "#760087": "#8e50c4",
    },
}


def _hex_to_rgb(h: str) -> RGB:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _dim_rgb(rgb: RGB, factor: float = 0.65) -> RGB:
    return (int(rgb[0] * factor), int(rgb[1] * factor), int(rgb[2] * factor))


def _unify_clawd_color(hx: str) -> str:
    rgb = _hex_to_rgb(hx)
    ref = min((CLAWD_BODY_RGB, CLAWD_SHADE_RGB), key=lambda c: math.dist(rgb, c))
    if math.dist(rgb, ref) > CLAWD_COLOR_TOLERANCE:
        return hx
    return "#{:02x}{:02x}{:02x}".format(*ref)


_BODY_RGBS = frozenset(
    c for rgb in (CLAWD_BODY_RGB, CLAWD_SHADE_RGB) for c in (rgb, _dim_rgb(rgb))
)


def is_body_rgb(rgb: RGB) -> bool:
    """True for Clawd's own body pixels (lit or dimmed), False for eyes and props."""
    return rgb in _BODY_RGBS


def body_palette(dim: bool = False) -> Tuple[RGB, RGB]:
    """Return Clawd's (body, eye) colors."""
    colors = (CLAWD_BODY_RGB, CLAWD_EYE_BG_RGB)
    return (_dim_rgb(colors[0]), _dim_rgb(colors[1])) if dim else colors


def _is_clawd_orange(hx: str) -> bool:
    r, g, b = _hex_to_rgb(hx)
    return r >= 170 and 85 <= g <= 145 and 65 <= b <= 115 and (r - b) >= 80


def _compute_anchor_x(w: int, h: int, palette_hex: List[str], frames: List[bytes]) -> float:
    """Return Clawd's horizontal body center in frame coordinates so animations align on transition."""
    orange_idx = {i for i, hx in enumerate(palette_hex) if _is_clawd_orange(hx)}
    if not orange_idx or not frames:
        return (w - 1) / 2.0

    def frame_orange_bbox(buf: bytes) -> tuple[int, int, int]:
        min_x, max_x, cnt = w, -1, 0
        for y in range(h):
            row = y * w
            for x in range(w):
                if buf[row + x] in orange_idx:
                    cnt += 1
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
        return cnt, min_x, max_x

    cnt0, mn0, mx0 = frame_orange_bbox(frames[0])
    if cnt0 >= 40:
        return (mn0 + mx0) / 2.0
    best = max((frame_orange_bbox(f) for f in frames), key=lambda t: t[0])
    if best[0] > 0:
        return (best[1] + best[2]) / 2.0
    return (w - 1) / 2.0


@dataclass
class PixelAnimation:
    name: str
    source: str
    category: str
    w: int
    h: int
    fps: float
    palette_hex: List[str]
    frames: List[bytes]  # each frame is w*h bytes (255 = transparent)
    anchor_x: Optional[float] = None

    def __post_init__(self) -> None:
        if self.anchor_x is None:
            self.anchor_x = _compute_anchor_x(self.w, self.h, self.palette_hex, self.frames)

    @property
    def frame_duration(self) -> float:
        return 1.0 / max(1.0, self.fps)

    def palette_rgb(self, dim: bool = False) -> List[RGB]:
        out: List[RGB] = []
        for hx in self.palette_hex:
            rgb = _hex_to_rgb(hx)
            out.append(_dim_rgb(rgb) if dim else rgb)
        return out

    def body_center(self, flip: bool = False) -> float:
        """Clawd's horizontal body center in frame coordinates."""
        ax = self.anchor_x if self.anchor_x is not None else (self.w - 1) / 2.0
        return (self.w - 1 - ax) if flip else ax

    def _centered_left(self, out_w: int, flip: bool) -> int:
        return int(round((out_w - 1) / 2.0 - self.body_center(flip)))

    def stage_left(self, out_w: int, flip: bool = False, x_offset: int = 0) -> int:
        """Stage column of the frame's left edge, kept fully inside the stage."""
        if out_w <= self.w:
            return 0
        return max(0, min(out_w - self.w, self._centered_left(out_w, flip) + x_offset))

    def fit_offset(self, out_w: int, flip: bool = False, x_offset: int = 0) -> int:
        """Closest offset from center to `x_offset` at which the whole frame fits the stage."""
        if out_w < self.w:
            return 0
        return self.stage_left(out_w, flip, x_offset) - self._centered_left(out_w, flip)

    def render_frame(
        self,
        frame_idx: int,
        dim: bool = False,
        target_w: Optional[int] = None,
        target_h_rows: Optional[int] = None,
        flip: bool = False,
        x_offset: int = 0,
        color_mode: Optional[str] = None,
    ) -> List[str]:
        """Render a single frame as Unicode half-block (▀/▄/█) truecolor lines."""
        grid = self.compose_frame(
            frame_idx,
            dim=dim,
            target_w=target_w,
            target_h_rows=target_h_rows,
            flip=flip,
            x_offset=x_offset,
        )
        return encode_half_blocks(grid, color_mode=color_mode)

    def compose_frame(
        self,
        frame_idx: int,
        dim: bool = False,
        target_w: Optional[int] = None,
        target_h_rows: Optional[int] = None,
        flip: bool = False,
        x_offset: int = 0,
    ) -> PixelGrid:
        """Place a single frame on a pixel grid with an even number of rows.

        Each terminal row represents 2 vertical pixels (top, bottom).
        When target_w / target_h_rows are provided, fits cleanly (bottom-aligned vertically,
        centered horizontally + optional x_offset) inside a fixed TUI enclosure.
        """
        buf = self.frames[frame_idx % len(self.frames)]
        pal = self.palette_rgb(dim=dim)
        w, h = self.w, self.h

        out_w = target_w if target_w is not None else w
        x_start = (w - out_w) // 2 if w > out_w else 0
        span = min(w, out_w)
        left_pad = self.stage_left(out_w, flip, x_offset)
        right_pad = out_w - left_pad - span

        grid: PixelGrid = []
        # Pad 1 transparent pixel row at the top when h is odd so the bottom pixel
        # (Clawd's feet at y = h - 1) always sits flush on the ground.
        if h % 2 == 1:
            grid.append([None] * out_w)
        for y in range(h):
            row: List[Optional[RGB]] = [None] * left_pad
            for dx in range(span):
                x = (w - 1 - (x_start + dx)) if flip else (x_start + dx)
                idx = buf[y * w + x]
                row.append(None if idx == 255 else pal[idx])
            row.extend([None] * right_pad)
            grid.append(row)

        if target_h_rows is not None:
            target_h = target_h_rows * 2
            if len(grid) > target_h:
                grid = grid[-target_h:]
            else:
                grid = [[None] * out_w for _ in range(target_h - len(grid))] + grid
        return grid


def encode_half_blocks(grid: PixelGrid, color_mode: Optional[str] = None) -> List[str]:
    """Encode a pixel grid (even number of rows) as half-block terminal lines."""
    rows: List[str] = []
    for top_row, bot_row in zip(grid[::2], grid[1::2]):
        parts: List[str] = []
        for top, bot in zip(top_row, bot_row):
            if top is None and bot is None:
                parts.append(" ")
            elif top is None:
                c = fg(bot, color_mode=color_mode)
                parts.append(f"{c}▄{RESET if c else ''}")
            elif bot is None:
                c = fg(top, color_mode=color_mode)
                parts.append(f"{c}▀{RESET if c else ''}")
            elif top == bot:
                c = fg(top, color_mode=color_mode)
                parts.append(f"{c}█{RESET if c else ''}")
            else:
                cf = fg(top, color_mode=color_mode)
                cb = bg(bot, color_mode=color_mode)
                parts.append(f"{cf}{cb}▀{RESET if (cf or cb) else ''}")
        rows.append("".join(parts))
    return rows


@lru_cache(maxsize=1)
def load_ripped_animations(path: Path = RIPPED_JSON) -> Dict[str, PixelAnimation]:
    """Load raw animations keyed by their source key in ripped_animations.json."""
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    result: Dict[str, PixelAnimation] = {}
    for name, entry in raw.items():
        w = int(entry["w"])
        h = int(entry["h"])
        cur = bytearray(255 if ch == "." else int(ch, 36) for ch in entry["base"])
        frames: List[bytes] = [bytes(cur)]
        for delta in entry["deltas"]:
            if delta:
                for token in delta.split(","):
                    pos = int(token[:-1], 36)
                    ch = token[-1]
                    cur[pos] = 255 if ch == "." else int(ch, 36)
            frames.append(bytes(cur))
        recolors = PROP_RECOLORS.get(name, {})
        result[name] = PixelAnimation(
            name=name,
            source=entry.get("source", "unknown"),
            category=entry.get("category", "Core"),
            w=w,
            h=h,
            fps=float(entry.get("fps", 12.0)),
            palette_hex=[recolors.get(hx) or _unify_clawd_color(hx) for hx in entry["palette"]],
            frames=frames,
        )
    return result


def get_pixel_animation(key: str) -> Optional[PixelAnimation]:
    """Look up a PixelAnimation by canonical ID (e.g. 'sleeping') or raw source key ('VSCodeSleep')."""
    raw = load_ripped_animations()
    if key in raw:
        return raw[key]
    meta = resolve_anim(key)
    if meta and meta.source in raw:
        return raw[meta.source]
    return None


def list_canonical_ids() -> List[str]:
    raw = load_ripped_animations()
    return [cid for cid, meta in ANIM_CATALOG.items() if meta.source in raw]
