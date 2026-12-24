"""CLI entrypoint for Clawd Pet (terminal Tamagotchi)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from .pet import HOOK_EVENTS, PetState, StateLock, StateLockedError, get_state_path, load_state, save_state
from .sprites import CLAWD_BODY_RGB, RESET, Pose, detect_color_mode, fg, render_pose
from .tui import CALL_BADGE, TamagotchiApp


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


def format_status_line(state: PetState, color: bool = False) -> str:
    """Format a compact one-line status string for prompts and status bars."""
    badges = []
    if state.deprecated:
        badges.append("DEPRECATED")
    elif state.is_critical:
        badges.append("CRITICAL")
    elif state.sitter_active:
        badges.append("SITTER")
    elif state.is_working:
        badges.append("WORK")
    if state.pending_call is not None:
        kind = str(state.pending_call.get("kind", ""))
        badges.append(f"!{CALL_BADGE.get(kind, 'CALL')}")

    badge_str = f" [{' '.join(badges)}]" if badges else ""
    vitals = (
        f"FUL:{int(round(state.hunger))} "
        f"HAP:{int(round(state.happiness))} "
        f"NRG:{int(round(state.energy))} "
        f"HYG:{int(round(state.hygiene))} "
        f"HP:{int(round(state.health))} "
        f"¢{state.credits}"
    )
    header = f"{state.name} ({state.mood} · {state.stage.title()})"
    if color:
        body = fg(CLAWD_BODY_RGB)
        return f"{body}{header}{RESET} {vitals}{badge_str}"
    return f"{header} {vitals}{badge_str}"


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
        "--status",
        action="store_true",
        help="Print a read-only one-line pet status summary and exit.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print pet status as JSON (implies --status) and exit.",
    )
    parser.add_argument(
        "--event",
        choices=list(HOOK_EVENTS),
        default=None,
        help="Record an external coding hook event (commit, tests-pass, tests-fail, session-done) and exit.",
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help="Run a stdio MCP server so coding agents can inspect and care for Clawd.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors in --poses and --status.",
    )
    parser.add_argument(
        "--bell",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable terminal alert bell on attention calls.",
    )
    parser.add_argument(
        "--season",
        choices=["auto", "christmas", "none"],
        default=None,
        help="Seasonal event mode: auto (calendar dates), christmas, or none.",
    )

    args = parser.parse_args(argv)

    if args.poses:
        use_color = (not args.no_color) and (detect_color_mode() != "none")
        print_poses(color=use_color)
        return 0

    state_path = Path(args.state).expanduser() if args.state else get_state_path()

    if args.mcp:
        from .mcp import run_mcp_server

        return run_mcp_server(state_path=state_path, name=args.name)

    if args.event:
        try:
            with StateLock(state_path, timeout=0.5):
                state = load_state(path=state_path, name=args.name)
                applied, msg = state.apply_hook_event(args.event)
                if applied:
                    save_state(state, state_path)
                print(msg)
                return 0
        except StateLockedError as exc:
            print(f"clawd-pet: {exc}", file=sys.stderr)
            return 1

    if args.status or args.json:
        state = load_state(path=state_path, name=args.name, readonly=True)
        if args.json:
            print(json.dumps(state.status_dict()))
        else:
            use_color = (not args.no_color) and (detect_color_mode() != "none")
            print(format_status_line(state, color=use_color))
        return 0

    app = TamagotchiApp(state_path=state_path, name=args.name, mode=args.mode, bell=args.bell, event=args.season)
    try:
        app.run()
    except StateLockedError as exc:
        print(f"clawd-pet: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
