"""Half-block Unicode truecolor renderer for ripped official Clawd pixel animations.

Never modifies ripped_animations.json; supports render-time horizontal flip and
bottom-aligned odd-height pairing so Clawd always sits flush on the ground.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from .animations import ANIM_CATALOG, resolve_anim
from .sprites import RESET, RGB, bg, fg

RIPPED_JSON = Path(__file__).resolve().parent / "ripped_animations.json"


def _hex_to_rgb(h: str) -> RGB:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _dim_rgb(rgb: RGB, factor: float = 0.65) -> RGB:
    return (int(rgb[0] * factor), int(rgb[1] * factor), int(rgb[2] * factor))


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
        """Render a single frame as Unicode half-block (▀/▄/█) truecolor lines.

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
        if out_w > w:
            ax = self.anchor_x if self.anchor_x is not None else (w - 1) / 2.0
            eff_cx = (w - 1 - ax) if flip else ax
            base_left = int(round((out_w - 1) / 2.0 - eff_cx))
        else:
            base_left = 0
        max_left = max(0, out_w - span)
        left_pad = max(0, min(max_left, base_left + x_offset)) if out_w > w else 0
        right_pad = out_w - left_pad - span

        # Bottom-align pixel pairing: pad 1 transparent pixel at the top when h is odd
        # so the bottom pixel (Clawd's feet at y = h - 1) always sits flush on the ground.
        y_start = -1 if (h % 2 == 1) else 0

        rows: List[str] = []
        for y in range(y_start, h, 2):
            y_bot = y + 1
            parts = [" " * left_pad] if left_pad else []
            for dx in range(span):
                x = (w - 1 - (x_start + dx)) if flip else (x_start + dx)
                top_idx = buf[y * w + x] if y >= 0 else 255
                bot_idx = buf[y_bot * w + x] if y_bot < h else 255
                if top_idx == 255 and bot_idx == 255:
                    parts.append(" ")
                elif top_idx == 255:
                    c = fg(pal[bot_idx], color_mode=color_mode)
                    parts.append(f"{c}▄{RESET if c else ''}")
                elif bot_idx == 255:
                    c = fg(pal[top_idx], color_mode=color_mode)
                    parts.append(f"{c}▀{RESET if c else ''}")
                elif top_idx == bot_idx:
                    c = fg(pal[top_idx], color_mode=color_mode)
                    parts.append(f"{c}█{RESET if c else ''}")
                else:
                    cf = fg(pal[top_idx], color_mode=color_mode)
                    cb = bg(pal[bot_idx], color_mode=color_mode)
                    parts.append(f"{cf}{cb}▀{RESET if (cf or cb) else ''}")
            if right_pad:
                parts.append(" " * right_pad)
            rows.append("".join(parts))

        if target_h_rows is not None:
            if len(rows) > target_h_rows:
                rows = rows[-target_h_rows:]
            elif len(rows) < target_h_rows:
                rows = ([" " * out_w] * (target_h_rows - len(rows))) + rows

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
        result[name] = PixelAnimation(
            name=name,
            source=entry.get("source", "unknown"),
            category=entry.get("category", "Core"),
            w=w,
            h=h,
            fps=float(entry.get("fps", 12.0)),
            palette_hex=list(entry["palette"]),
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
