"""Standalone dev asset viewer for Clawd animations (never imported by the Tamagotchi)."""

from __future__ import annotations

import argparse
import sys
import time
from typing import Optional

from .animations import ANIM_CATALOG, ANIM_LIST, resolve_anim
from .pixel_renderer import get_pixel_animation
from .sprites import ANIMATION_ORDER, ANIMATIONS, CLAWD_ACCENT_RGB, RESET, fg, render_pose


def list_all() -> None:
    print(f"Canonical ripped animations ({len(ANIM_LIST)}):")
    for a in ANIM_LIST:
        px = get_pixel_animation(a.id)
        dims = f"{px.w:>2}x{px.h:<2} {len(px.frames):>3}f" if px else "missing"
        print(f"  {a.id:<20} {a.label:<19} [{a.role:<9}] {dims}  (src: {a.source})")
    print(f"\nCompact sequences ({len(ANIMATION_ORDER)}):")
    print("  " + ", ".join(ANIMATION_ORDER))


def preview(name: str, flip: bool = False, cycles: int = 1) -> int:
    meta = resolve_anim(name)
    if meta is not None:
        px = get_pixel_animation(meta.id)
        if not px:
            print(f"Missing ripped data for {meta.id}", file=sys.stderr)
            return 1
        rows_h = (px.h + 1) // 2
        if not sys.stdout.isatty():
            print(f"=== {meta.label} ({meta.id}, src={meta.source}, {len(px.frames)}f) ===")
            for line in px.render_frame(meta.hero_frame, flip=flip):
                print("  " + line)
            return 0
        sys.stdout.write("\x1b[?25l")
        try:
            for _ in range(cycles):
                for fi in range(len(px.frames)):
                    lines = px.render_frame(fi, flip=flip)
                    hdr = f"{fg(CLAWD_ACCENT_RGB)}{meta.label} ({meta.id}) [{fi + 1}/{len(px.frames)}]{RESET}"
                    sys.stdout.write(f"\r{hdr}\x1b[K\n")
                    for line in lines:
                        sys.stdout.write(f"  {line}\x1b[K\n")
                    sys.stdout.flush()
                    time.sleep(1.0 / max(1.0, meta.fps))
                    sys.stdout.write(f"\x1b[{rows_h + 1}A")
            sys.stdout.write(f"\x1b[{rows_h + 1}B\n")
        finally:
            sys.stdout.write("\x1b[?25h")
            sys.stdout.flush()
        return 0

    if name in ANIMATIONS:
        seq = ANIMATIONS[name]
        if not sys.stdout.isatty():
            print(f"=== Compact :: {name} ===")
            for line in render_pose(seq[0], color=True):
                if line.strip():
                    print("  " + line)
            return 0
        sys.stdout.write("\x1b[?25l")
        try:
            for _ in range(cycles):
                for pose in seq:
                    lines = render_pose(pose, color=True)
                    hdr = f"{fg(CLAWD_ACCENT_RGB)}Compact — {name}{RESET} {pose.particle}"
                    sys.stdout.write(f"\r{hdr}\x1b[K\n")
                    for line in lines:
                        sys.stdout.write(f"  {line}\x1b[K\n")
                    sys.stdout.flush()
                    time.sleep(pose.duration)
                    sys.stdout.write("\x1b[5A")
            sys.stdout.write("\x1b[5B\n")
        finally:
            sys.stdout.write("\x1b[?25h")
            sys.stdout.flush()
        return 0

    print(f"Unknown animation '{name}'. Run `python3 -m clawd_pet.gallery --list`.", file=sys.stderr)
    return 1


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m clawd_pet.gallery", description="Dev asset viewer for Clawd animations.")
    parser.add_argument("name", nargs="?", default=None, help="Canonical ID, source key, or compact sequence name.")
    parser.add_argument("--list", action="store_true", help="List all animations.")
    parser.add_argument("--flip", action="store_true", help="Mirror horizontally at render time.")
    parser.add_argument("--cycles", type=int, default=1, help="Loop count.")
    args = parser.parse_args(argv)

    if args.list or args.name is None:
        list_all()
        return 0
    return preview(args.name, flip=args.flip, cycles=args.cycles)


if __name__ == "__main__":
    raise SystemExit(main())
