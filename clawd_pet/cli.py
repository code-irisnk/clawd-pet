"""CLI entrypoint for Clawd Pet (terminal Tamagotchi)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from .pet import StateLockedError, get_state_path
from .sprites import CLAWD_BODY_RGB, RESET, Pose, detect_color_mode, fg, render_pose
from .tui import TamagotchiApp


def print_poses(color: bool = True) -> None:
    """Print the official compact Claude Code terminal poses side by side."""
    specs = [
        ("default", Pose()),
        ("look-left", Pose(eyes="left")),
        ("look-right", Pose(eyes="right")),
        ("look-top-left", Pose(eyes="top_left")),
        ("look-top-right", Pose(eyes="top_right")),
        ("arms-up", Pose(left_arm="up", right_arm="up")),
        ("sleep", Pose(eyes="closed")),
        ("squint", Pose(eyes="squint")),
        ("dead", Pose(eyes="dead")),
    ]
    per_row = 3
    for start in range(0, len(specs), per_row):
        chunk = specs[start : start + per_row]
        rendered = [render_pose(p, color=color) for _, p in chunk]
        for r in range(1, 4):
            print("    ".join(f"  {sprite[r]}  " for sprite in rendered))
        labels = []
        for name, _ in chunk:
            label = f"{name:^13}"
            labels.append(f"{fg(CLAWD_BODY_RGB)}{label}{RESET}" if color else label)
        print("    ".join(labels))
        print()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clawd-pet",
        description="Official Claude Code Clawd terminal Tamagotchi.",
    )
    parser.add_argument(
        "-n",
        "--name",
        default=None,
        help="Custom pet name.",
    )
    parser.add_argument(
        "-m",
        "--mode",
        choices=["hd", "compact"],
        default=None,
        help="Render mode: hd (ripped Desktop/VS Code pixel animations) or compact (3-row terminal Clawd).",
    )
    parser.add_argument(
        "--state",
        default=None,
        help="Path to JSON save file (default: ~/.local/share/clawd-pet/state.json).",
    )
    parser.add_argument(
        "--poses",
        action="store_true",
        help="Print the official compact Clawd poses and exit.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors in --poses.",
    )
    parser.add_argument(
        "--bell",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable terminal alert bell on attention calls.",
    )

    args = parser.parse_args(argv)

    if args.poses:
        use_color = (not args.no_color) and (detect_color_mode() != "none")
        print_poses(color=use_color)
        return 0

    state_path = Path(args.state).expanduser() if args.state else get_state_path()
    app = TamagotchiApp(state_path=state_path, name=args.name, mode=args.mode, bell=args.bell)
    try:
        app.run()
    except StateLockedError as exc:
        print(f"clawd-pet: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
