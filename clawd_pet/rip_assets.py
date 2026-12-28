"""Extract official Clawd pixel animations from local Claude installs and official GIFs.

Sources:
  - Claude Desktop:  /usr/lib/claude-desktop/resources/app.asar (clawd-quest 25 animations)
  - VS Code ext:     ~/.vscode/extensions/anthropic.claude-code-*/webview/index.js (3 animations)
  - claude.ai web:   official Clawd GIFs on the 55x37 pixel-art grid (5 animations)
  - Claude Code CLI: /opt/claude-code/bin/claude or ~/.local/share/claude/versions/* (1 SVG)

Outputs a compact, self-contained JSON bundle at clawd_pet/ripped_animations.json using
delta-encoded base36 pixel frames so the file stays small and loads instantaneously.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DESKTOP_ASAR = Path("/usr/lib/claude-desktop/resources/app.asar")
VSCODE_GLOB = str(Path.home() / ".vscode/extensions/anthropic.claude-code-*/webview/index.js")
CLAUDE_CLI_PATHS = [Path("/opt/claude-code/bin/claude")]
CLAUDE_CLI_GLOB = str(Path.home() / ".local/share/claude/versions/*")
OUTPUT_PATH = Path(__file__).resolve().parent / "ripped_animations.json"

MAX_SPRITE_WIDTH = 44  # matches TUI ENCLOSURE_INNER

# (left, right) columns to trim from sprites slightly wider than the enclosure.
# Scaling instead would drop pixel columns from Clawd's eyes and legs.
TRIM_X: Dict[str, Tuple[int, int]] = {"Frozen": (2, 2), "Blooming": (1, 0)}

CLAUDE_WEB_GIFS: List[Tuple[str, str, str]] = [
    ("Clawd-Lurking.gif",   "Lurking",   "Core"),
    ("Clawd-RacingCar.gif", "RacingCar", "Persona"),
    ("Clawd-Book.gif",      "Book",      "Persona"),
    ("Clawd-Soccer.gif",    "Soccer",    "Persona"),
    ("Clawd-Coffee.gif",    "Coffee",    "Reactive"),
]

CLAUDE_LOTTIE_ANIMS: List[Tuple[str, str, str]] = [
    ("xmas_1_ccad5a3ca.json",       "Snowman",    "Seasonal"),
    ("xmas_2_cbe9add05.json",       "IceSkating", "Seasonal"),
    ("linen_harbor_cdb31a948.json", "Gift",       "Seasonal"),
]

# From https://claude.dev/shared/video/acts/
CLAUDE_DEV_ACTS: List[Tuple[str, str, str]] = [
    ("Clawd-Heart.json",         "Heart",         "Reactive"),
    ("Clawd-Blooming.json",      "Blooming",      "Persona"),
    ("Clawd-ConfettiHappy.json", "ConfettiHappy", "Reactive"),
]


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


def _trim_columns(entry: Dict[str, Any], left: int, right: int) -> Dict[str, Any]:
    """Return an encoded entry with columns removed from its sides."""
    w, h = entry["w"], entry["h"]
    cur = [-1 if ch == "." else int(ch, 36) for ch in entry["base"]]

    def _trimmed() -> List[int]:
        return [v for y in range(h) for v in cur[y * w + left : (y + 1) * w - right]]

    frames = [_trimmed()]
    for delta in entry["deltas"]:
        for token in delta.split(",") if delta else []:
            cur[int(token[:-1], 36)] = -1 if token[-1] == "." else int(token[-1], 36)
        frames.append(_trimmed())
    return _encode_frames(
        w - left - right, h, entry["fps"], entry["palette"], frames, source=entry["source"], category=entry["category"]
    )


def _stage_sleigh(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Fit the 70px-wide Sleigh Ride on the 44x38 stage at full size by moving it, not scaling it.

    Clawd hops in, gallops off to the right, rides back in from the left and hops out.
    """
    out_w, out_h, top = 44, 38, 6
    w, h = entry["w"], entry["h"]
    cur = [-1 if ch == "." else int(ch, 36) for ch in entry["base"]]
    source_frames = [cur[:]]
    for delta in entry["deltas"]:
        for token in delta.split(",") if delta else []:
            cur[int(token[:-1], 36)] = -1 if token[-1] == "." else int(token[-1], 36)
        source_frames.append(cur[:])

    # Frames 10-25 are two gallop strides; playing them twice leaves time to cross the stage
    gallop = [*range(10, 26), *range(10, 28)]
    leaving, returning = 13, len(gallop) - 13
    travel = [round(43 * ((i + 1) / leaving) ** 2) for i in range(leaving)]
    travel += [-round(70 * (1 - (i + 1) / returning) ** 2) for i in range(returning)]
    shots = [(f, 0) for f in range(10)] + list(zip(gallop, travel)) + [(f, 0) for f in range(28, len(source_frames))]

    frames: List[List[int]] = []
    for f, dx in shots:
        # The sleigh's runners sit 2px below Clawd's feet; lower the standing poses to the same ground
        dy = 2 if f <= 3 or f >= 35 else 0
        grid = [-1] * (out_w * out_h)
        for i, v in enumerate(source_frames[f]):
            x, y = i % w + 1 + dx, i // w - top + dy
            if v >= 0 and 0 <= x < out_w and 0 <= y < out_h:
                grid[y * out_w + x] = v
        frames.append(grid)
    return _encode_frames(
        out_w, out_h, entry["fps"], entry["palette"], frames, source=entry["source"], category=entry["category"]
    )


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
        if name in TRIM_X:
            out[name] = _trim_columns(out[name], *TRIM_X[name])
    if "Sleigh" in out:
        out["Sleigh"] = _stage_sleigh(out["Sleigh"])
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


def rip_claude_web(gif_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Extract the 5 official claude.ai Clawd GIF animations sampled on their 55x37 pixel-art grid."""
    if gif_dir is None or not gif_dir.exists():
        return {}
    try:
        from PIL import Image
    except ImportError:
        return {}

    out: Dict[str, Dict[str, Any]] = {}
    for filename, source_key, category in CLAUDE_WEB_GIFS:
        gif_path = gif_dir / filename
        if not gif_path.exists():
            continue

        im = Image.open(gif_path)
        n_frames = getattr(im, "n_frames", 1)
        src_w, src_h = im.size
        grid_cols, grid_rows = 55, 37
        xs_c = [int(round((i + 0.5) * src_w / grid_cols)) for i in range(grid_cols)]
        ys_c = [int(round((j + 0.5) * src_h / grid_rows)) for j in range(grid_rows)]

        raw_grids: List[List[List[Tuple[int, int, int, int]]]] = []
        min_x, min_y, max_x, max_y = grid_cols, grid_rows, -1, -1

        for fi in range(n_frames):
            im.seek(fi)
            rgba = im.convert("RGBA")
            px_load = rgba.load()
            frame_grid: List[List[Tuple[int, int, int, int]]] = []
            for gy, sy in enumerate(ys_c):
                row: List[Tuple[int, int, int, int]] = []
                for gx, sx in enumerate(xs_c):
                    pix = px_load[sx, sy]
                    row.append(pix)
                    if pix[3] > 128:
                        if gx < min_x:
                            min_x = gx
                        if gx > max_x:
                            max_x = gx
                        if gy < min_y:
                            min_y = gy
                        if gy > max_y:
                            max_y = gy
                frame_grid.append(row)
            raw_grids.append(frame_grid)

        if max_x < min_x or max_y < min_y:
            continue

        crop_w = max_x - min_x + 1
        crop_h = max_y - min_y + 1
        if crop_w > MAX_SPRITE_WIDTH:
            out_w = MAX_SPRITE_WIDTH
            out_h = max(1, int(round(crop_h * (MAX_SPRITE_WIDTH / crop_w))))
        else:
            out_w, out_h = crop_w, crop_h

        # Crop (and nearest-neighbor scale if wider than TUI enclosure) each frame
        cropped_frames: List[List[Optional[str]]] = []
        color_counts: Dict[str, int] = {}

        for frame_grid in raw_grids:
            if (out_w, out_h) != (crop_w, crop_h):
                crop_im = Image.new("RGBA", (crop_w, crop_h))
                crop_px = crop_im.load()
                for y in range(crop_h):
                    for x in range(crop_w):
                        crop_px[x, y] = frame_grid[min_y + y][min_x + x]
                scaled = crop_im.resize((out_w, out_h), Image.Resampling.NEAREST)
                s_px = scaled.load()
                flat_hex: List[Optional[str]] = []
                for y in range(out_h):
                    for x in range(out_w):
                        r, g, b, a = s_px[x, y]
                        if a > 128:
                            hx = f"#{r:02x}{g:02x}{b:02x}"
                            color_counts[hx] = color_counts.get(hx, 0) + 1
                            flat_hex.append(hx)
                        else:
                            flat_hex.append(None)
            else:
                flat_hex = []
                for y in range(crop_h):
                    row = frame_grid[min_y + y]
                    for x in range(crop_w):
                        r, g, b, a = row[min_x + x]
                        if a > 128:
                            hx = f"#{r:02x}{g:02x}{b:02x}"
                            color_counts[hx] = color_counts.get(hx, 0) + 1
                            flat_hex.append(hx)
                        else:
                            flat_hex.append(None)
            cropped_frames.append(flat_hex)

        # Build palette sorted by frequency (guaranteed <= 36 for base36 encoding)
        sorted_cols = [hx for hx, _ in sorted(color_counts.items(), key=lambda kv: -kv[1])]
        if len(sorted_cols) > 36:
            sorted_cols = sorted_cols[:36]
        pal_idx = {hx: i for i, hx in enumerate(sorted_cols)}

        def _nearest_pal(hx: str) -> int:
            if hx in pal_idx:
                return pal_idx[hx]
            r, g, b = int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)
            best_i, best_d = 0, 10**9
            for i, ph in enumerate(sorted_cols):
                pr, pg, pb = int(ph[1:3], 16), int(ph[3:5], 16), int(ph[5:7], 16)
                d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
                if d < best_d:
                    best_d = d
                    best_i = i
            pal_idx[hx] = best_i
            return best_i

        encoded_frames: List[List[int]] = [
            [-1 if hx is None else _nearest_pal(hx) for hx in flat]
            for flat in cropped_frames
        ]

        out[source_key] = _encode_frames(
            out_w, out_h, 12.0, sorted_cols, encoded_frames, source="claude-web", category=category
        )

    return out


def _parse_smil_dur(s: str) -> float:
    s = s.strip()
    if s.endswith("ms"):
        return float(s[:-2]) / 1000.0
    if s.endswith("s"):
        return float(s[:-1])
    return float(s)


def _cubic_bezier_y(x_target: float, x1: float, y1: float, x2: float, y2: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(16):
        u = 0.5 * (lo + hi)
        inv = 1.0 - u
        bx = 3 * inv * inv * u * x1 + 3 * inv * u * u * x2 + u * u * u
        if bx < x_target:
            lo = u
        else:
            hi = u
    u = 0.5 * (lo + hi)
    inv = 1.0 - u
    return 3 * inv * inv * u * y1 + 3 * inv * u * u * y2 + u * u * u


def _eval_smil(anim_el: ET.Element, t: float) -> List[float]:
    dur = _parse_smil_dur(anim_el.attrib.get("dur", "1s"))
    begin = _parse_smil_dur(anim_el.attrib.get("begin", "0s"))
    u = ((t - begin) % dur) / dur
    vals = [[float(x) for x in v.strip().split()] for v in anim_el.attrib["values"].split(";")]
    n = len(vals)
    if "keyTimes" in anim_el.attrib:
        kt = [float(x) for x in anim_el.attrib["keyTimes"].split(";")]
    else:
        kt = [i / max(1, n - 1) for i in range(n)]
    splines = None
    if anim_el.attrib.get("calcMode") == "spline" and "keySplines" in anim_el.attrib:
        splines = [[float(x) for x in s.strip().split()] for s in anim_el.attrib["keySplines"].split(";")]
    seg = 0
    for i in range(n - 1):
        if u <= kt[i + 1] or i == n - 2:
            seg = i
            break
    span = max(1e-9, kt[seg + 1] - kt[seg])
    frac = max(0.0, min(1.0, (u - kt[seg]) / span))
    if splines and seg < len(splines):
        x1, y1, x2, y2 = splines[seg]
        frac = _cubic_bezier_y(frac, x1, y1, x2, y2)
    a, b = vals[seg], vals[seg + 1]
    return [a[j] + (b[j] - a[j]) * frac for j in range(len(a))]


def _mat_mul(
    A: Tuple[float, float, float, float, float, float],
    B: Tuple[float, float, float, float, float, float],
) -> Tuple[float, float, float, float, float, float]:
    return (
        A[0] * B[0] + A[1] * B[3], A[0] * B[1] + A[1] * B[4], A[0] * B[2] + A[1] * B[5] + A[2],
        A[3] * B[0] + A[4] * B[3], A[3] * B[1] + A[4] * B[4], A[3] * B[2] + A[4] * B[5] + A[5],
    )


def _mat_translate(tx: float, ty: float) -> Tuple[float, float, float, float, float, float]:
    return (1.0, 0.0, tx, 0.0, 1.0, ty)


def _mat_rotate(deg: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[float, float, float, float, float, float]:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return _mat_mul(_mat_translate(cx, cy), _mat_mul((c, -s, 0.0, s, c, 0.0), _mat_translate(-cx, -cy)))


def _mat_inv(M: Tuple[float, float, float, float, float, float]) -> Tuple[float, float, float, float, float, float]:
    a, b, tx, c, d, ty = M
    det = a * d - b * c
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, -(ia * tx + ib * ty), ic, id_, -(ic * tx + id_ * ty))


def _parse_svg_transform(s: str) -> Tuple[float, float, float, float, float, float]:
    M = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    for m in re.finditer(r"(translate|rotate)\(([^)]+)\)", s or ""):
        kind = m.group(1)
        args = [float(v) for v in re.split(r"[\s,]+", m.group(2).strip())]
        if kind == "translate":
            M = _mat_mul(M, _mat_translate(args[0], args[1] if len(args) > 1 else 0.0))
        elif kind == "rotate":
            M = _mat_mul(M, _mat_rotate(args[0], args[1] if len(args) > 1 else 0.0, args[2] if len(args) > 2 else 0.0))
    return M


def _rasterize_cooking_svg(
    svg_str: str, num_frames: int = 32, period: float = 2.6, cell: int = 8
) -> Dict[str, Any]:
    root = ET.fromstring(svg_str)
    vb = [float(x) for x in root.attrib["viewBox"].split()]
    w = int(round(vb[2] / cell))
    h = int(round(vb[3] / cell))
    palette: List[str] = []
    pal_idx: Dict[str, int] = {}

    def get_col(hx: str) -> int:
        hx = hx.lower()
        if hx not in pal_idx:
            pal_idx[hx] = len(palette)
            palette.append(hx)
        return pal_idx[hx]

    def draw_node(
        el: ET.Element,
        t: float,
        parent_M: Tuple[float, float, float, float, float, float],
        parent_op: float,
        grid: List[int],
    ) -> None:
        tag = el.tag.split("}")[-1]
        if tag in ("title", "animate", "animateTransform"):
            return
        M = _mat_mul(parent_M, _parse_svg_transform(el.attrib.get("transform", "")))
        op = float(el.attrib.get("opacity", "1.0"))
        attrs = dict(el.attrib)
        for child in el:
            ctag = child.tag.split("}")[-1]
            if ctag == "animate":
                aname = child.attrib["attributeName"]
                val = _eval_smil(child, t)[0]
                if aname == "opacity":
                    op = val
                else:
                    attrs[aname] = str(val)
            elif ctag == "animateTransform":
                vals = _eval_smil(child, t)
                ttype = child.attrib.get("type", "translate")
                if ttype == "translate":
                    M = _mat_mul(M, _mat_translate(vals[0], vals[1] if len(vals) > 1 else 0.0))
                elif ttype == "rotate":
                    M = _mat_mul(
                        M,
                        _mat_rotate(vals[0], vals[1] if len(vals) > 1 else 0.0, vals[2] if len(vals) > 2 else 0.0),
                    )
        eff_op = parent_op * op
        if eff_op < 0.25:
            return

        if tag == "g":
            for child in el:
                draw_node(child, t, M, eff_op, grid)
            return

        invM = _mat_inv(M)
        if tag == "rect":
            fill = attrs.get("fill", "none")
            if fill == "none":
                return
            rx, ry = float(attrs.get("x", 0)), float(attrs.get("y", 0))
            rw, rh = float(attrs.get("width", 0)), float(attrs.get("height", 0))
            if rw <= 0.5 or rh <= 0.5:
                return
            ci = get_col(fill)
            for gy in range(h):
                py = (gy + 0.5) * cell
                for gx in range(w):
                    px = (gx + 0.5) * cell
                    lx = invM[0] * px + invM[1] * py + invM[2]
                    ly = invM[3] * px + invM[4] * py + invM[5]
                    if rx <= lx < rx + rw and ry <= ly < ry + rh:
                        grid[gy * w + gx] = ci
        elif tag == "path":
            d = attrs.get("d", "")
            fill = attrs.get("fill", "none")
            stroke = attrs.get("stroke", "none")
            if fill != "none":
                rects: List[Tuple[float, float, float, float]] = []
                for m in re.finditer(r"M(-?[\d.]+)\s+(-?[\d.]+)h(-?[\d.]+)v(-?[\d.]+)", d):
                    rx, ry, rw, rh = map(float, m.groups())
                    if rw < 0:
                        rx, rw = rx + rw, -rw
                    if rh < 0:
                        ry, rh = ry + rh, -rh
                    rects.append((rx, ry, rw, rh))
                ci = get_col(fill)
                for gy in range(h):
                    py = (gy + 0.5) * cell
                    for gx in range(w):
                        px = (gx + 0.5) * cell
                        lx = invM[0] * px + invM[1] * py + invM[2]
                        ly = invM[3] * px + invM[4] * py + invM[5]
                        for rx, ry, rw, rh in rects:
                            if rx <= lx < rx + rw and ry <= ly < ry + rh:
                                grid[gy * w + gx] = ci
                                break
            if stroke != "none":
                m_line = re.match(r"M(-?[\d.]+)\s+(-?[\d.]+)L(-?[\d.]+)\s+(-?[\d.]+)", d.strip())
                if m_line:
                    x1, y1, x2, y2 = map(float, m_line.groups())
                    sw = float(attrs.get("stroke-width", 8)) / 2.0
                    dx, dy = x2 - x1, y2 - y1
                    length = math.hypot(dx, dy)
                    ux, uy = dx / length, dy / length
                    ci = get_col(stroke)
                    for gy in range(h):
                        py = (gy + 0.5) * cell
                        for gx in range(w):
                            px = (gx + 0.5) * cell
                            lx = invM[0] * px + invM[1] * py + invM[2]
                            ly = invM[3] * px + invM[4] * py + invM[5]
                            proj = (lx - x1) * ux + (ly - y1) * uy
                            if -sw <= proj <= length + sw:
                                perp = abs((lx - x1) * (-uy) + (ly - y1) * ux)
                                if perp <= sw:
                                    grid[gy * w + gx] = ci

    frames: List[List[int]] = []
    ident = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    for fi in range(num_frames):
        t = (fi / num_frames) * period
        grid = [-1] * (w * h)
        for child in root:
            draw_node(child, t, ident, 1.0, grid)
        frames.append(grid)

    return _encode_frames(w, h, 12.0, palette, frames, source="claude-code-cli", category="CLI")


def rip_claude_code_cli(cli_paths: Optional[List[Path]] = None) -> Dict[str, Dict[str, Any]]:
    """Extract the official clawd-cooking SMIL animated SVG from the Claude Code CLI binary."""
    candidates: List[Path] = []
    if cli_paths is not None:
        candidates.extend(cli_paths)
    else:
        candidates.extend(CLAUDE_CLI_PATHS)
        candidates.extend(Path(p) for p in sorted(glob.glob(CLAUDE_CLI_GLOB), reverse=True))

    marker = b"<title>Clawd stirs a steaming pot</title>"
    for path in candidates:
        if not path.exists() or not path.is_file():
            continue
        raw = path.read_bytes()
        idx = raw.find(marker)
        if idx == -1:
            continue
        start = raw.rfind(b"<svg", max(0, idx - 300), idx)
        end = raw.find(b"</svg>", idx)
        if start == -1 or end == -1:
            continue
        svg_str = raw[start : end + 6].decode("utf-8", errors="strict")
        return {"Cooking": _rasterize_cooking_svg(svg_str)}
    return {}


def _eval_lottie_opacity(o_prop: Dict[str, Any], frame: int) -> float:
    k = o_prop.get("k")
    if isinstance(k, (int, float)):
        return float(k)
    if isinstance(k, list) and k and isinstance(k[0], dict):
        val = 0.0
        for kf in k:
            if frame >= kf["t"]:
                s = kf.get("s", [0])
                val = float(s[0] if isinstance(s, list) else s)
            else:
                break
        return val
    return 100.0


def _rasterize_pixel_lottie(obj: Dict[str, Any], source: str, category: str, cell: int = 50) -> Dict[str, Any]:
    """Rasterize a grid-aligned pixel-art Lottie JSON (2750x1850 @ 50px cells) into base+deltas."""
    n_frames = int(obj["op"])
    fps = float(obj.get("fr", 12.0))

    groups: List[Tuple[List[Tuple[int, int, int, int]], str, Dict[str, Any]]] = []
    min_gx = min_gy = 10**9
    max_gx = max_gy = -10**9
    x_off: Optional[float] = None

    for layer in obj.get("layers", []):
        for sh in layer.get("shapes", []):
            rects: List[Tuple[int, int, int, int]] = []
            color: Optional[str] = None
            op_prop: Dict[str, Any] = {"k": 100}
            for it in sh.get("it", []):
                ty = it.get("ty")
                if ty == "rc":
                    px, py = it["p"]["k"]
                    sw, shh = it["s"]["k"]
                    x0 = px - sw / 2.0
                    y0 = py - shh / 2.0
                    if x_off is None:
                        x_off = x0 % cell
                    gx0 = int(round((x0 - x_off) / cell))
                    gy0 = int(round(y0 / cell))
                    gw = int(round(sw / cell))
                    gh = int(round(shh / cell))
                    rects.append((gx0, gy0, gw, gh))
                    min_gx = min(min_gx, gx0)
                    min_gy = min(min_gy, gy0)
                    max_gx = max(max_gx, gx0 + gw)
                    max_gy = max(max_gy, gy0 + gh)
                elif ty == "fl":
                    c = it["c"]["k"]
                    color = f"#{round(c[0] * 255):02x}{round(c[1] * 255):02x}{round(c[2] * 255):02x}"
                    op_prop = it.get("o", {"k": 100})
            if rects and color is not None:
                groups.append((rects, color, op_prop))

    w = max_gx - min_gx
    h = max_gy - min_gy
    palette: List[str] = []
    pal_idx: Dict[str, int] = {}

    def get_col(hx: str) -> int:
        if hx not in pal_idx:
            pal_idx[hx] = len(palette)
            palette.append(hx)
        return pal_idx[hx]

    frames: List[List[int]] = []
    for fi in range(n_frames):
        grid = [-1] * (w * h)
        # Lottie paints shapes from last to first (index 0 is front-most)
        for rects, color, op_prop in reversed(groups):
            if _eval_lottie_opacity(op_prop, fi) < 50.0:
                continue
            ci = get_col(color)
            for gx0, gy0, gw, gh in rects:
                for yy in range(gy0 - min_gy, gy0 - min_gy + gh):
                    row_off = yy * w
                    for xx in range(gx0 - min_gx, gx0 - min_gx + gw):
                        grid[row_off + xx] = ci
        frames.append(grid)

    return _encode_frames(w, h, fps, palette, frames, source=source, category=category)


def _rasterize_path_lottie(obj: Dict[str, Any], source: str, category: str, cell: int = 50) -> Dict[str, Any]:
    """Rasterize a claude.dev act, whose pixels are 4-point paths on a sideways-offset 50px grid.

    Sampling each cell at its center ignores the sub-cell slivers some acts carry along edges.
    """
    groups: List[Tuple[List[Tuple[float, float, float, float]], str, Dict[str, Any]]] = []
    edge_votes: Dict[int, int] = {}
    for layer in obj.get("layers", []):
        for sh in layer.get("shapes", []):
            boxes: List[Tuple[float, float, float, float]] = []
            color: Optional[str] = None
            op_prop: Dict[str, Any] = {"k": 100}
            for it in sh.get("it", []):
                if it.get("ty") == "sh":
                    xs = [p[0] for p in it["ks"]["k"]["v"]]
                    ys = [p[1] for p in it["ks"]["k"]["v"]]
                    boxes.append((min(xs), min(ys), max(xs), max(ys)))
                    if max(xs) - min(xs) > cell * 0.9:
                        vote = round(min(xs)) % cell
                        edge_votes[vote] = edge_votes.get(vote, 0) + 1
                elif it.get("ty") == "fl":
                    c = it["c"]["k"]
                    color = f"#{round(c[0] * 255):02x}{round(c[1] * 255):02x}{round(c[2] * 255):02x}"
                    op_prop = it.get("o", {"k": 100})
            if boxes and color is not None:
                groups.append((boxes, color, op_prop))

    x_off = max(edge_votes, key=lambda v: edge_votes[v]) - cell
    cols, rows = int(obj["w"]) // cell + 1, int(obj["h"]) // cell

    def cells(box: Tuple[float, float, float, float]) -> List[int]:
        x0, y0, x1, y1 = box
        gx0, gx1 = (math.ceil((x - x_off) / cell - 0.5) for x in (x0, x1))
        gy0, gy1 = (math.ceil(y / cell - 0.5) for y in (y0, y1))
        return [
            y * cols + x
            for y in range(max(0, gy0), min(rows, gy1))
            for x in range(max(0, gx0), min(cols, gx1))
        ]

    palette: List[str] = []
    painted: List[Tuple[List[int], int, Dict[str, Any]]] = []
    for boxes, color, op_prop in groups:
        covered = [i for box in boxes for i in cells(box)]
        if not covered:
            continue
        if color not in palette:
            palette.append(color)
        painted.append((covered, palette.index(color), op_prop))

    frames: List[List[int]] = []
    for fi in range(int(obj["op"])):
        grid = [-1] * (cols * rows)
        # Lottie paints shapes from last to first (index 0 is front-most)
        for covered, ci, op_prop in reversed(painted):
            if _eval_lottie_opacity(op_prop, fi) >= 50.0:
                for i in covered:
                    grid[i] = ci
        frames.append(grid)

    used = [divmod(i, cols) for f in frames for i, v in enumerate(f) if v >= 0]
    top, bottom = min(y for y, _ in used), max(y for y, _ in used) + 1
    left, right = min(x for _, x in used), max(x for _, x in used) + 1
    cropped = [[v for y in range(top, bottom) for v in f[y * cols + left : y * cols + right]] for f in frames]
    return _encode_frames(
        right - left, bottom - top, float(obj.get("fr", 12.0)), palette, cropped, source=source, category=category
    )


def rip_claude_lottie(lottie_dir: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Extract official Clawd Lottie JSON animations (seasonal and claude.dev acts)."""
    if lottie_dir is None or not lottie_dir.exists():
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for filename, source_key, category in CLAUDE_LOTTIE_ANIMS:
        path = lottie_dir / filename
        if not path.exists():
            continue
        obj = json.loads(path.read_text(encoding="utf-8"))
        out[source_key] = _rasterize_pixel_lottie(obj, source="claude-web", category=category)
    for filename, source_key, category in CLAUDE_DEV_ACTS:
        path = lottie_dir / filename
        if not path.exists():
            continue
        entry = _rasterize_path_lottie(json.loads(path.read_text(encoding="utf-8")), "claude-dev", category)
        if source_key in TRIM_X:
            entry = _trim_columns(entry, *TRIM_X[source_key])
        out[source_key] = entry
    return out


def rip_all(
    output_path: Path = OUTPUT_PATH,
    gif_dir: Optional[Path] = None,
    lottie_dir: Optional[Path] = None,
    merge: bool = False,
) -> Dict[str, Dict[str, Any]]:
    combined: Dict[str, Dict[str, Any]] = {}
    if merge and output_path.exists():
        combined.update(json.loads(output_path.read_text(encoding="utf-8")))
    desktop = rip_claude_desktop()
    vscode = rip_vscode_extension()
    web = rip_claude_web(gif_dir=gif_dir)
    lottie = rip_claude_lottie(lottie_dir=lottie_dir)
    cli = rip_claude_code_cli()
    combined.update(desktop)
    combined.update(vscode)
    combined.update(web)
    combined.update(lottie)
    combined.update(cli)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(combined, separators=(",", ":")), encoding="utf-8")
    return combined


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Extract official Clawd pixel animations.")
    parser.add_argument("--gif-dir", type=Path, default=None, help="Directory containing official claude.ai Clawd GIFs.")
    parser.add_argument("--lottie-dir", type=Path, default=None, help="Directory containing official Clawd Lottie JSONs.")
    parser.add_argument("--merge", action="store_true", help="Preserve existing animations in ripped_animations.json when re-extracting.")
    args = parser.parse_args()

    anims = rip_all(gif_dir=args.gif_dir, lottie_dir=args.lottie_dir, merge=args.merge)
    by_src: Dict[str, int] = {}
    for meta in anims.values():
        by_src[meta["source"]] = by_src.get(meta["source"], 0) + 1
    print(f"Extracted {len(anims)} animations -> {OUTPUT_PATH} ({OUTPUT_PATH.stat().st_size:,} bytes)")
    for src, cnt in sorted(by_src.items()):
        print(f"  {src}: {cnt}")
