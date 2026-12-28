"""Hand-drawn in-between frames that connect HD animation clips.

Most official clips start and end on the same neutral pose and join up untouched. For the
rest, `Anim.enter` / `Anim.leave` in the catalog name the in-between to draw:

  crouch    Clawd ducks before popping into (or out of) a different pose
  hat       headgear drops onto Clawd's head, or lifts off
  skirt     the hula skirt is pulled up, or down
  sink      the finished snowman sinks into the ground
  offstage  incompatible with a standing Clawd: he walks off first and back on afterwards

Clips too wide to play where Clawd has wandered to make him walk to the nearest spot that fits.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .pixel_renderer import STAGE_W, PixelAnimation, PixelGrid, body_palette, get_pixel_animation, is_body_rgb

STEP_S = 1.0 / 12.0  # in-betweens run at the official clips' frame rate
POSE_W = 24
CENTER_LEFT = (STAGE_W - POSE_W) // 2  # stage column of a centered Clawd
STRIDE_START, STRIDE_FRAMES = 5, 5     # one stride of the official walk clip
STRIDE_PX = 4                          # most ground covered per stride
FOOTWEAR_ROWS = 8  # bottom pixel rows left out when headgear drops, so skates stay on the ice

NEUTRAL = (
    "....################....",
    "....################....",
    "....##@@########@@##....",
    "....##@@########@@##....",
    "########################",
    "########################",
    "########################",
    "########################",
    "....################....",
    "....################....",
    "....################....",
    "....################....",
    "....##..##....##..##....",
    "....##..##....##..##....",
    "....##..##....##..##....",
    "....##..##....##..##....",
)

CROUCH = (
    "....################....",
    "....################....",
    "....##@@########@@##....",
    "....##@@########@@##....",
    "....################....",
    "########################",
    "########################",
    "########################",
    "########################",
    "....################....",
    "....################....",
    "....##..##....##..##....",
    "....##..##....##..##....",
)

DUCK = (
    "...##################...",
    "...##################...",
    "...##################...",
    "...##@@@########@@@##...",
    "...##################...",
    "########################",
    "########################",
    "########################",
    "...##################...",
    "...##..##......##..##...",
)

POSES: Dict[str, Tuple[str, ...]] = {"neutral": NEUTRAL, "crouch": CROUCH, "duck": DUCK}

# Vertical offsets (pixels, negative = up) of the outfit or prop, in entering order
PROP_PATHS: Dict[str, Tuple[int, ...]] = {
    "hat": (-14, -8, -3),
    "skirt": (5, 3, 1),
    "sink": (28, 21, 14, 7),
}


@dataclass(frozen=True)
class InBetween:
    """One drawn frame: a Clawd pose, optionally with a clip's outfit on its way on or off."""

    pose: str                             # a key of POSES, or "walk"
    left: int                             # stage column of the 24px wide pose
    walk_frame: int = 0
    flip: bool = False
    prop_from: Optional[PixelAnimation] = None
    prop_frame: int = 0
    prop_dy: int = 0
    prop_flip: bool = False
    prop_x_offset: int = 0
    prop_headgear: bool = False


def neutral_left(px: PixelAnimation, flip: bool, x_offset: int) -> int:
    """Stage column where a neutral pose must stand to line up with this clip's body."""
    return CENTER_LEFT + px.fit_offset(STAGE_W, flip, x_offset)


def walk_to(src_left: int, dst_left: int) -> List[InBetween]:
    """Walk to another spot in whole strides, so Clawd never slides while standing."""
    distance = dst_left - src_left
    steps = math.ceil(abs(distance) / STRIDE_PX) * STRIDE_FRAMES
    return [
        InBetween(
            "walk", src_left + round(distance * (i + 1) / steps),
            walk_frame=STRIDE_START + i % STRIDE_FRAMES, flip=distance < 0,
        )
        for i in range(steps)
    ]


def hop_to(src_left: int, dst_left: int) -> List[InBetween]:
    """Duck out of an interrupted pose, landing at another spot if needed."""
    return [InBetween("duck", (src_left + dst_left) // 2), InBetween("crouch", dst_left)]


def join(kind: str, px: PixelAnimation, flip: bool, x_offset: int, leaving: bool) -> List[InBetween]:
    """In-betweens that take a neutral Clawd into a clip, or out of it when leaving."""
    left = neutral_left(px, flip, x_offset)
    if kind == "crouch":
        return [InBetween("crouch", left)]
    path = PROP_PATHS.get(kind, ())
    return [
        InBetween(
            "neutral", left, prop_from=px, prop_frame=-1 if leaving else 0, prop_dy=dy,
            prop_flip=flip, prop_x_offset=x_offset, prop_headgear=kind == "hat",
        )
        for dy in (reversed(path) if leaving else path)
    ]


def _prop_pixels(grid: PixelGrid) -> List[Tuple[int, int]]:
    """Pixels that are neither Clawd's body nor his eyes (dark patches touching the body)."""
    h, w = len(grid), len(grid[0])
    out: List[Tuple[int, int]] = []
    seen = set()
    for y in range(h):
        for x in range(w):
            rgb = grid[y][x]
            if rgb is None or is_body_rgb(rgb) or (x, y) in seen:
                continue
            if sum(rgb) >= 70:
                out.append((x, y))
                continue
            patch, todo, on_body = [], [(x, y)], False
            seen.add((x, y))
            while todo:
                cx, cy = todo.pop()
                patch.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if not (0 <= nx < w and 0 <= ny < h) or (nx, ny) in seen:
                        continue
                    near = grid[ny][nx]
                    if near is None:
                        continue
                    if is_body_rgb(near):
                        on_body = True
                    elif sum(near) < 70:
                        seen.add((nx, ny))
                        todo.append((nx, ny))
            if not on_body:
                out.extend(patch)
    return out


def draw(frame: InBetween, w: int, rows: int, dim: bool = False) -> PixelGrid:
    """Paint an in-between onto an empty stage, feet on the ground."""
    h = rows * 2
    if frame.pose == "walk":
        walk = get_pixel_animation("walk")
        assert walk is not None
        return walk.compose_frame(
            frame.walk_frame, dim=dim, target_w=w, target_h_rows=rows,
            flip=frame.flip, x_offset=frame.left - CENTER_LEFT,
        )
    grid: PixelGrid = [[None] * w for _ in range(h)]
    body, eye = body_palette(dim)
    pose = POSES[frame.pose]
    for y, line in enumerate(pose, start=h - len(pose)):
        for x, ch in enumerate(line, start=frame.left):
            if ch != "." and 0 <= x < w:
                grid[y][x] = eye if ch == "@" else body

    if frame.prop_from is not None:
        src = frame.prop_from.compose_frame(
            frame.prop_frame, dim=dim, target_w=w, target_h_rows=rows,
            flip=frame.prop_flip, x_offset=frame.prop_x_offset,
        )
        for x, y in _prop_pixels(src):
            if frame.prop_headgear and y >= h - FOOTWEAR_ROWS:
                continue
            if 0 <= y + frame.prop_dy < h:
                grid[y + frame.prop_dy][x] = src[y][x]
    return grid


def shift_columns(grid: PixelGrid, dx: int) -> PixelGrid:
    """Move the whole stage sideways, dropping whatever leaves it."""
    w = len(grid[0])
    if dx == 0:
        return grid
    if abs(dx) >= w:
        return [[None] * w for _ in grid]
    gap: List[None] = [None] * abs(dx)
    return [gap + row[:-dx] if dx > 0 else row[-dx:] + gap for row in grid]
