"""Extract official Clawd pixel animations from local Claude Desktop and VS Code installs.

Sources:
  - Claude Desktop: /usr/lib/claude-desktop/resources/app.asar (clawd-quest 25 animations)
  - VS Code ext:    ~/.vscode/extensions/anthropic.claude-code-*/webview/index.js (3 animations)

Outputs a compact, self-contained JSON bundle at clawd_pet/ripped_animations.json using
delta-encoded base36 pixel frames so the file stays small and loads instantaneously.
"""

from __future__ import annotations

import glob
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DESKTOP_ASAR = Path("/usr/lib/claude-desktop/resources/app.asar")
VSCODE_GLOB = str(Path.home() / ".vscode/extensions/anthropic.claude-code-*/webview/index.js")
OUTPUT_PATH = Path(__file__).resolve().parent / "ripped_animations.json"


def _to_base36(n: int) -> str:
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if n == 0:
        return "0"
    out = []
    while n > 0:
        n, r = divmod(n, 36)
        out.append(digits[r])
    return "".join(reversed(out))


def _encode_frames(
    w: int, h: int, fps: float, palette: List[str], frames: List[List[int]], source: str, category: str
) -> Dict[str, Any]:
    """Encode a list of flat pixel arrays (-1 = transparent, >=0 = palette index) into base+deltas."""
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"

    def pix_ch(v: int) -> str:
        return "." if v < 0 else digits[v]

    base = "".join(pix_ch(v) for v in frames[0])
    deltas: List[str] = []
    prev = frames[0]
    for cur in frames[1:]:
        changes = []
        for i, (a, b) in enumerate(zip(prev, cur)):
            if a != b:
                changes.append(f"{_to_base36(i)}{pix_ch(b)}")
        deltas.append(",".join(changes))
        prev = cur
    return {
        "source": source,
        "category": category,
        "w": w,
        "h": h,
        "fps": fps,
        "palette": palette,
        "base": base,
        "deltas": deltas,
    }


def rip_claude_desktop(asar_path: Path = DESKTOP_ASAR) -> Dict[str, Dict[str, Any]]:
    """Extract the 25 official clawd-quest sprite animations from Claude Desktop's app.asar."""
    if not asar_path.exists():
        return {}

    raw = asar_path.read_bytes()
    marker = raw.find(b"clawd-quest: no sprite data")
    if marker == -1:
        return {}

    start = raw.rfind(b"BreakDancing:{cat:", max(0, marker - 400_000), marker)
    if start == -1:
        return {}
    # Find the opening `{` of `te={BreakDancing:...}`
    obj_start = raw.rfind(b"{", max(0, start - 10), start)
    obj_end = raw.rfind(b"};", start, marker) + 1
    js_obj = raw[obj_start:obj_end].decode("utf-8", errors="strict")

    # Evaluate pure JS object literal (which may use "...".split(...) minification) in an isolated Node vm
    proc = subprocess.run(
        [
            "node",
            "-e",
            "const vm=require('vm'),fs=require('fs');"
            "const src=fs.readFileSync(0,'utf8');"
            "const obj=vm.runInNewContext('('+src+')',{});"
            "process.stdout.write(JSON.stringify(obj));",
        ],
        input=js_obj,
        capture_output=True,
        text=True,
        check=True,
    )
    parsed: Dict[str, Any] = json.loads(proc.stdout)

    out: Dict[str, Dict[str, Any]] = {}
    for name, entry in parsed.items():
        out[name] = {
            "source": "claude-desktop",
            "category": entry.get("cat", "Core"),
            "w": int(entry["w"]),
            "h": int(entry["h"]),
            "fps": float(entry.get("fps", 12)),
            "palette": [c.lower() for c in entry["palette"]],
            "base": entry["base"],
            "deltas": entry["deltas"],
        }
    return out


def _parse_svg_rects(d: str) -> List[Tuple[int, int, int, int]]:
    rects: List[Tuple[int, int, int, int]] = []
    for m in re.finditer(r"M(-?\d+)\s+(-?\d+)h(-?\d+)v(-?\d+)", d):
        x, y, w, h = map(int, m.groups())
        if w < 0:
            x += w
            w = -w
        if h < 0:
            y += h
            h = -h
        rects.append((x, y, w, h))
    return rects


def rip_vscode_extension(glob_pattern: str = VSCODE_GLOB) -> Dict[str, Dict[str, Any]]:
    """Extract the 3 official Clawd animations (Laptop/Work, Sleep, Wake) from the VS Code extension."""
    matches = sorted(glob.glob(glob_pattern))
    if not matches:
        return {}

    txt = Path(matches[-1]).read_text(encoding="utf-8", errors="replace")
    sig = "M4 0h16v2h-16zM4 2h2v2h-2zM8 2h8v2h-8z"
    sig_pos = txt.find(sig)
    if sig_pos == -1:
        return {}

    # Walk back to the `var <name>=` declaration right before the 3 sequences and frame array
    decl_start = txt.rfind("var ", max(0, sig_pos - 1500), sig_pos)
    arr_end = txt.find("]];", sig_pos)
    if decl_start == -1 or arr_end == -1:
        return {}

    snippet = txt[decl_start : arr_end + 2]
    m_all = re.search(
        r"var\s+\w+=(\[\[.*?\]\]),\w+=(\[\[.*?\]\]),\w+=\d+,\w+=(\[\[.*?\]\]),\w+=(\[\[.*?\]\])$",
        snippet,
    )
    if not m_all:
        return {}

    seq_laptop = json.loads(m_all.group(1))
    seq_sleep = json.loads(m_all.group(2))
    seq_wake = json.loads(m_all.group(3))
    ic_frames: List[List[str]] = json.loads(m_all.group(4))

    # Layer palette: 0=body (#d97757), 1=shade (#bf694d), 2=eyes (#000000), 3=props (#94a3b8)
    palette = ["#d97757", "#bf694d", "#000000", "#cbd5e1"]

    def build_seq(name: str, seq: List[List[int]], category: str) -> Dict[str, Any]:
        # Compute tight bounding box across all frames in this sequence
        used_indices = sorted({fi for fi, _ in seq})
        min_x, max_x, min_y, max_y = 0, 24, 0, 16
        parsed_layers: Dict[int, List[Tuple[int, List[Tuple[int, int, int, int]]]]] = {}
        for fi in used_indices:
            layers = []
            for layer_idx, d in enumerate(ic_frames[fi]):
                rects = _parse_svg_rects(d)
                for x, y, w, h in rects:
                    min_x = min(min_x, x)
                    max_x = max(max_x, x + w)
                    min_y = min(min_y, y)
                    max_y = max(max_y, y + h)
                layers.append((layer_idx, rects))
            parsed_layers[fi] = layers

        W = max_x - min_x
        H = max_y - min_y
        # Ensure even height for clean half-block rendering
        if H % 2 == 1:
            min_y -= 1
            H += 1

        expanded_frames: List[List[int]] = []
        for fi, hold in seq:
            grid = [-1] * (W * H)
            for layer_idx, rects in parsed_layers[fi]:
                for x, y, rw, rh in rects:
                    for yy in range(y, y + rh):
                        row_off = (yy - min_y) * W
                        for xx in range(x, x + rw):
                            grid[row_off + (xx - min_x)] = layer_idx
            for _ in range(max(1, int(hold))):
                expanded_frames.append(grid)

        return _encode_frames(W, H, 12.0, palette, expanded_frames, source="vscode-extension", category=category)

    return {
        "VSCodeLaptop": build_seq("VSCodeLaptop", seq_laptop, "VSCode"),
        "VSCodeSleep": build_seq("VSCodeSleep", seq_sleep, "VSCode"),
        "VSCodeWake": build_seq("VSCodeWake", seq_wake, "VSCode"),
    }


def rip_all(output_path: Path = OUTPUT_PATH) -> Dict[str, Dict[str, Any]]:
    combined: Dict[str, Dict[str, Any]] = {}
    desktop = rip_claude_desktop()
    vscode = rip_vscode_extension()
    combined.update(desktop)
    combined.update(vscode)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(combined, separators=(",", ":")), encoding="utf-8")
    return combined


if __name__ == "__main__":
    anims = rip_all()
    by_src: Dict[str, int] = {}
    for meta in anims.values():
        by_src[meta["source"]] = by_src.get(meta["source"], 0) + 1
    print(f"Extracted {len(anims)} animations -> {OUTPUT_PATH} ({OUTPUT_PATH.stat().st_size:,} bytes)")
    for src, cnt in sorted(by_src.items()):
        print(f"  {src}: {cnt}")
