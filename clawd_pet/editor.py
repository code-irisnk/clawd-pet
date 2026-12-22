"""Zero-dependency localhost web pixel-art editor for clawd_pet/ripped_animations.json.

Run with:
    python3 -m clawd_pet.editor
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .animations import BY_SOURCE_KEY
from .pixel_renderer import RIPPED_JSON, load_ripped_animations

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _to_base36(n: int) -> str:
    if n == 0:
        return "0"
    out: List[str] = []
    while n > 0:
        n, r = divmod(n, 36)
        out.append(DIGITS[r])
    return "".join(reversed(out))


def decode_entry(entry: Dict[str, Any]) -> List[List[int]]:
    """Decode a ripped_animations.json entry into flat int frames (-1 = transparent)."""
    cur = [-1 if ch == "." else int(ch, 36) for ch in entry["base"]]
    frames: List[List[int]] = [list(cur)]
    for delta in entry["deltas"]:
        if delta:
            for token in delta.split(","):
                pos = int(token[:-1], 36)
                ch = token[-1]
                cur[pos] = -1 if ch == "." else int(ch, 36)
        frames.append(list(cur))
    return frames


def encode_animation(
    w: int,
    h: int,
    fps: float,
    palette: List[str],
    frames: List[List[int]],
    source: str = "custom",
    category: str = "Core",
) -> Dict[str, Any]:
    """Encode flat int frames (-1 = transparent, 0..35 = palette index) into base+deltas."""
    if w <= 0 or h <= 0:
        raise ValueError("Width and height must be positive.")
    if not frames:
        raise ValueError("Animation must have at least one frame.")
    if len(palette) > 36:
        raise ValueError("Palette supports at most 36 colors (base36 encoding).")
    for hx in palette:
        if not HEX_COLOR_RE.match(hx):
            raise ValueError(f"Invalid hex color: {hx!r}")

    expected_len = w * h
    max_idx = len(palette) - 1
    for fi, frame in enumerate(frames):
        if len(frame) != expected_len:
            raise ValueError(f"Frame {fi} has length {len(frame)}, expected {expected_len}.")
        for v in frame:
            if v < -1 or v > max_idx:
                raise ValueError(f"Frame {fi} contains out-of-range palette index {v}.")

    def pix_ch(v: int) -> str:
        return "." if v < 0 else DIGITS[v]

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
        "w": int(w),
        "h": int(h),
        "fps": float(fps),
        "palette": [c.lower() for c in palette],
        "base": base,
        "deltas": deltas,
    }


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    payload = json.dumps(data, separators=(",", ":"))
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


EDITOR_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Clawd Pet Pixel Editor</title>
<style>
  :root {
    --bg: #141418;
    --panel: #1d1e24;
    --border: #2f323d;
    --text: #e6e8ef;
    --muted: #949bb0;
    --accent: #d97757;
    --accent2: #f5c2a8;
    --ok: #4ade80;
    --warn: #facc15;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font: 13px/1.4 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column;
  }
  header {
    display: flex; align-items: center; gap: 10px; padding: 8px 12px;
    background: var(--panel); border-bottom: 1px solid var(--border); flex-wrap: wrap;
  }
  header h1 { margin: 0; font-size: 14px; color: var(--accent); margin-right: 8px; }
  button, select, input[type="number"], input[type="text"] {
    background: #252730; color: var(--text); border: 1px solid var(--border);
    border-radius: 4px; padding: 4px 8px; font: inherit; cursor: pointer;
  }
  button:hover { border-color: var(--accent); }
  button.active { background: var(--accent); color: #141418; border-color: var(--accent); font-weight: 700; }
  button.primary { background: var(--accent); color: #141418; border-color: var(--accent); font-weight: 700; }
  #status { margin-left: auto; color: var(--muted); }
  #status.dirty { color: var(--warn); }
  #status.saved { color: var(--ok); }
  main { flex: 1; display: flex; min-height: 0; }
  aside {
    width: 220px; background: var(--panel); border-right: 1px solid var(--border);
    display: flex; flex-direction: column; min-height: 0;
  }
  #filter { margin: 8px; cursor: text; }
  #anim-list { flex: 1; overflow-y: auto; padding: 0 6px 8px; }
  .anim-item {
    padding: 5px 8px; border-radius: 4px; cursor: pointer; display: flex;
    justify-content: space-between; align-items: center; gap: 4px;
  }
  .anim-item:hover { background: #262833; }
  .anim-item.selected { background: #332724; color: var(--accent2); }
  .anim-meta { color: var(--muted); font-size: 11px; }
  .workspace { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  .toolbar {
    display: flex; align-items: center; gap: 6px; padding: 8px 12px;
    border-bottom: 1px solid var(--border); flex-wrap: wrap; background: #181920;
  }
  .sep { width: 1px; height: 20px; background: var(--border); margin: 0 4px; }
  .stage-wrap {
    flex: 1; display: flex; min-height: 0; overflow: hidden;
  }
  .canvas-area {
    flex: 1; display: flex; align-items: center; justify-content: center;
    overflow: auto; padding: 16px; position: relative;
  }
  canvas#stage {
    image-rendering: pixelated; cursor: crosshair;
    box-shadow: 0 0 0 1px var(--border), 0 8px 24px rgba(0,0,0,0.45);
  }
  .right-panel {
    width: 210px; background: var(--panel); border-left: 1px solid var(--border);
    padding: 10px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px;
  }
  .section-title { font-size: 11px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.05em; }
  .palette { display: flex; flex-wrap: wrap; gap: 5px; }
  .swatch {
    width: 24px; height: 24px; border-radius: 4px; border: 2px solid transparent;
    cursor: pointer; position: relative;
  }
  .swatch.selected { border-color: #ffffff; box-shadow: 0 0 0 1px #000; }
  .swatch.eraser {
    background: repeating-conic-gradient(#555 0% 25%, #2a2a2a 0% 50%) 50% / 10px 10px;
  }
  .timeline {
    background: var(--panel); border-top: 1px solid var(--border);
    padding: 8px 12px; display: flex; flex-direction: column; gap: 6px;
  }
  .timeline-controls { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .frame-strip {
    display: flex; gap: 4px; overflow-x: auto; padding: 2px 0;
  }
  .frame-btn {
    min-width: 30px; padding: 3px 5px; font-size: 11px; text-align: center;
  }
  .frame-btn.current { background: var(--accent); color: #141418; border-color: var(--accent); font-weight: 700; }
  .hint { color: var(--muted); font-size: 11px; }
</style>
</head>
<body>
<header>
  <h1>Clawd Pixel Editor</h1>
  <button id="btn-save" class="primary" title="Ctrl+S">Save JSON</button>
  <button id="btn-export-png" title="Download horizontal spritesheet PNG">Export PNG</button>
  <button id="btn-import-png" title="Import horizontal spritesheet PNG (w*N x h)">Import PNG</button>
  <input id="file-import" type="file" accept="image/png" hidden>
  <button id="btn-rebuild-cows" title="Regenerate cows/ files">Rebuild Cows</button>
  <span id="status">Loading...</span>
</header>
<main>
  <aside>
    <input id="filter" type="text" placeholder="Filter animations...">
    <div id="anim-list"></div>
  </aside>
  <div class="workspace">
    <div class="toolbar">
      <button id="tool-paint" class="active" title="B">Paint (B)</button>
      <button id="tool-erase" title="E or Right-Click">Erase (E)</button>
      <button id="tool-pick" title="I">Pick (I)</button>
      <button id="tool-fill" title="G">Fill (G)</button>
      <div class="sep"></div>
      <button id="btn-undo" title="Ctrl+Z">Undo</button>
      <button id="btn-redo" title="Ctrl+Y">Redo</button>
      <div class="sep"></div>
      <button id="btn-grid" class="active">Grid</button>
      <button id="btn-onion">Onion</button>
      <button id="btn-zoom-out">-</button>
      <span id="zoom-label">14x</span>
      <button id="btn-zoom-in">+</button>
      <div class="sep"></div>
      <label class="hint">FPS <input id="fps-input" type="number" min="1" max="60" step="1" style="width:52px"></label>
      <span id="coords" class="hint" style="margin-left:auto">x:- y:-</span>
    </div>
    <div class="stage-wrap">
      <div class="canvas-area">
        <canvas id="stage"></canvas>
      </div>
      <div class="right-panel">
        <div class="section-title">Animation</div>
        <div id="anim-info" class="hint">-</div>
        <div class="section-title">Palette (max 36)</div>
        <div id="palette" class="palette"></div>
        <div style="display:flex;gap:6px;align-items:center">
          <input id="color-picker" type="color" value="#000000" style="width:36px;height:28px;padding:0;border:none;background:none;cursor:pointer">
          <button id="btn-add-color">+ Add</button>
          <button id="btn-set-color" title="Replace selected swatch hex">Edit</button>
        </div>
        <div class="section-title">Shortcuts</div>
        <div class="hint">
          Left drag: paint<br>
          Right drag: erase<br>
          B/E/I/G: tools<br>
          Space: play/pause<br>
          , / . : prev/next frame<br>
          Ctrl+Z / Y: undo/redo<br>
          Ctrl+S: save JSON
        </div>
      </div>
    </div>
    <div class="timeline">
      <div class="timeline-controls">
        <button id="btn-play">Play</button>
        <button id="btn-prev">&lt;</button>
        <span id="frame-label">0 / 0</span>
        <button id="btn-next">&gt;</button>
        <div class="sep"></div>
        <button id="btn-dup">Dup</button>
        <button id="btn-blank">+Blank</button>
        <button id="btn-del">Del</button>
        <button id="btn-move-l">Move &lt;</button>
        <button id="btn-move-r">Move &gt;</button>
        <div class="sep"></div>
        <button id="btn-trim-before" title="Drop all frames before current">Trim Before</button>
        <button id="btn-trim-after" title="Drop all frames after current">Trim After</button>
      </div>
      <div id="frame-strip" class="frame-strip"></div>
    </div>
  </div>
</main>
<script>
const state = {
  list: [],
  anim: null,
  frameIdx: 0,
  tool: 'paint',
  colorIdx: 0,
  zoom: 14,
  grid: true,
  onion: false,
  playing: false,
  playTimer: null,
  dirty: false,
  drawing: false,
  drawMode: 'paint',
  undo: [],
  redo: [],
};

const stage = document.getElementById('stage');
const ctx = stage.getContext('2d');
const statusEl = document.getElementById('status');

function setStatus(msg, cls = '') {
  statusEl.textContent = msg;
  statusEl.className = cls;
}

function markDirty() {
  state.dirty = true;
  setStatus('Unsaved changes (Ctrl+S)', 'dirty');
}

function cloneFrames(frames) {
  return frames.map(f => f.slice());
}

function pushUndo() {
  if (!state.anim) return;
  state.undo.push({
    frames: cloneFrames(state.anim.frames),
    palette: state.anim.palette.slice(),
    frameIdx: state.frameIdx,
  });
  if (state.undo.length > 60) state.undo.shift();
  state.redo = [];
}

function doUndo() {
  if (!state.undo.length || !state.anim) return;
  state.redo.push({
    frames: cloneFrames(state.anim.frames),
    palette: state.anim.palette.slice(),
    frameIdx: state.frameIdx,
  });
  const snap = state.undo.pop();
  state.anim.frames = snap.frames;
  state.anim.palette = snap.palette;
  state.frameIdx = Math.min(snap.frameIdx, state.anim.frames.length - 1);
  markDirty();
  renderAll();
}

function doRedo() {
  if (!state.redo.length || !state.anim) return;
  state.undo.push({
    frames: cloneFrames(state.anim.frames),
    palette: state.anim.palette.slice(),
    frameIdx: state.frameIdx,
  });
  const snap = state.redo.pop();
  state.anim.frames = snap.frames;
  state.anim.palette = snap.palette;
  state.frameIdx = Math.min(snap.frameIdx, state.anim.frames.length - 1);
  markDirty();
  renderAll();
}

function setTool(t) {
  state.tool = t;
  for (const id of ['paint', 'erase', 'pick', 'fill']) {
    document.getElementById('tool-' + id).classList.toggle('active', id === t);
  }
}

async function fetchList() {
  const res = await fetch('/api/animations');
  state.list = await res.json();
  renderList();
  const hashKey = decodeURIComponent(location.hash.replace(/^#/, ''));
  const target = state.list.find(a => a.key === hashKey || a.id === hashKey) || state.list[0];
  if (target) await loadAnim(target.key);
}

function renderList() {
  const q = document.getElementById('filter').value.trim().toLowerCase();
  const el = document.getElementById('anim-list');
  el.innerHTML = '';
  for (const item of state.list) {
    if (q && !item.key.toLowerCase().includes(q) && !item.id.toLowerCase().includes(q)) continue;
    const div = document.createElement('div');
    div.className = 'anim-item' + (state.anim && state.anim.key === item.key ? ' selected' : '');
    div.innerHTML = `<span>${item.id}</span><span class="anim-meta">${item.w}x${item.h} · ${item.frame_count}f</span>`;
    div.onclick = () => {
      if (state.dirty && !confirm('Discard unsaved changes?')) return;
      loadAnim(item.key);
    };
    el.appendChild(div);
  }
}

async function loadAnim(key) {
  stopPlay();
  const res = await fetch('/api/animation/' + encodeURIComponent(key));
  state.anim = await res.json();
  state.frameIdx = 0;
  state.colorIdx = 0;
  state.undo = [];
  state.redo = [];
  state.dirty = false;
  location.hash = encodeURIComponent(key);
  document.getElementById('fps-input').value = state.anim.fps;
  setStatus(`Loaded ${state.anim.key}`);
  renderList();
  renderAll();
}

function renderPalette() {
  const el = document.getElementById('palette');
  el.innerHTML = '';
  if (!state.anim) return;

  const er = document.createElement('div');
  er.className = 'swatch eraser' + (state.colorIdx === -1 ? ' selected' : '');
  er.title = 'Transparent (-1)';
  er.onclick = () => { state.colorIdx = -1; setTool('erase'); renderPalette(); };
  el.appendChild(er);

  state.anim.palette.forEach((hx, i) => {
    const sw = document.createElement('div');
    sw.className = 'swatch' + (state.colorIdx === i ? ' selected' : '');
    sw.style.background = hx;
    sw.title = `${i}: ${hx}`;
    sw.onclick = () => {
      state.colorIdx = i;
      document.getElementById('color-picker').value = hx;
      if (state.tool === 'erase') setTool('paint');
      renderPalette();
    };
    el.appendChild(sw);
  });
}

function renderTimeline() {
  if (!state.anim) return;
  const n = state.anim.frames.length;
  document.getElementById('frame-label').textContent = `f${state.frameIdx} / ${n - 1} (${n}f)`;
  const strip = document.getElementById('frame-strip');
  strip.innerHTML = '';
  for (let i = 0; i < n; i++) {
    const b = document.createElement('button');
    b.className = 'frame-btn' + (i === state.frameIdx ? ' current' : '');
    b.textContent = i;
    b.onclick = () => { state.frameIdx = i; renderCanvas(); renderTimeline(); };
    strip.appendChild(b);
  }
}

function renderCanvas() {
  if (!state.anim) return;
  const { w, h, palette, frames } = state.anim;
  const z = state.zoom;
  stage.width = w * z;
  stage.height = h * z;
  document.getElementById('zoom-label').textContent = z + 'x';
  document.getElementById('anim-info').textContent = `${state.anim.key} (${state.anim.id})\n${w}x${h} · ${frames.length} frames · ${state.anim.source}`;

  // Checkerboard transparency bg
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      ctx.fillStyle = ((x + y) & 1) ? '#1e2029' : '#262834';
      ctx.fillRect(x * z, y * z, z, z);
    }
  }

  // Onion skin (previous frame)
  if (state.onion && state.frameIdx > 0) {
    const prev = frames[state.frameIdx - 1];
    ctx.save();
    ctx.globalAlpha = 0.28;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const idx = prev[y * w + x];
        if (idx >= 0 && palette[idx]) {
          ctx.fillStyle = palette[idx];
          ctx.fillRect(x * z, y * z, z, z);
        }
      }
    }
    ctx.restore();
  }

  // Current frame
  const cur = frames[state.frameIdx];
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const idx = cur[y * w + x];
      if (idx >= 0 && palette[idx]) {
        ctx.fillStyle = palette[idx];
        ctx.fillRect(x * z, y * z, z, z);
      }
    }
  }

  // Grid overlay
  if (state.grid && z >= 6) {
    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = 0; x <= w; x++) {
      ctx.moveTo(x * z + 0.5, 0);
      ctx.lineTo(x * z + 0.5, h * z);
    }
    for (let y = 0; y <= h; y++) {
      ctx.moveTo(0, y * z + 0.5);
      ctx.lineTo(w * z, y * z + 0.5);
    }
    ctx.stroke();
  }
}

function renderAll() {
  renderPalette();
  renderCanvas();
  renderTimeline();
}

function pixelAtEvent(ev) {
  const rect = stage.getBoundingClientRect();
  const x = Math.floor((ev.clientX - rect.left) / state.zoom);
  const y = Math.floor((ev.clientY - rect.top) / state.zoom);
  if (!state.anim || x < 0 || y < 0 || x >= state.anim.w || y >= state.anim.h) return null;
  return { x, y };
}

function floodFill(x, y, targetVal) {
  const { w, h, frames } = state.anim;
  const buf = frames[state.frameIdx];
  const orig = buf[y * w + x];
  if (orig === targetVal) return;
  const stack = [[x, y]];
  while (stack.length) {
    const [cx, cy] = stack.pop();
    const pos = cy * w + cx;
    if (buf[pos] !== orig) continue;
    buf[pos] = targetVal;
    if (cx > 0) stack.push([cx - 1, cy]);
    if (cx + 1 < w) stack.push([cx + 1, cy]);
    if (cy > 0) stack.push([cx, cy - 1]);
    if (cy + 1 < h) stack.push([cx, cy + 1]);
  }
}

function applyToolAt(pt, modeOverride = null) {
  if (!pt || !state.anim) return;
  const mode = modeOverride || state.tool;
  const pos = pt.y * state.anim.w + pt.x;
  const buf = state.anim.frames[state.frameIdx];
  if (mode === 'pick') {
    const v = buf[pos];
    state.colorIdx = v;
    if (v >= 0 && state.anim.palette[v]) {
      document.getElementById('color-picker').value = state.anim.palette[v];
      setTool('paint');
    } else {
      setTool('erase');
    }
    renderPalette();
    return;
  }
  const val = mode === 'erase' ? -1 : state.colorIdx;
  if (mode === 'fill') {
    floodFill(pt.x, pt.y, val);
    markDirty();
    renderCanvas();
    return;
  }
  if (buf[pos] !== val) {
    buf[pos] = val;
    markDirty();
    renderCanvas();
  }
}

stage.addEventListener('contextmenu', e => e.preventDefault());
stage.addEventListener('mousedown', ev => {
  const pt = pixelAtEvent(ev);
  if (!pt) return;
  const mode = ev.button === 2 ? 'erase' : state.tool;
  if (mode !== 'pick') pushUndo();
  state.drawing = mode !== 'pick' && mode !== 'fill';
  state.drawMode = mode;
  applyToolAt(pt, mode);
});
window.addEventListener('mouseup', () => { state.drawing = false; });
stage.addEventListener('mousemove', ev => {
  const pt = pixelAtEvent(ev);
  document.getElementById('coords').textContent = pt ? `x:${pt.x} y:${pt.y}` : 'x:- y:-';
  if (state.drawing && pt) applyToolAt(pt, state.drawMode);
});

function stopPlay() {
  state.playing = false;
  if (state.playTimer) { clearInterval(state.playTimer); state.playTimer = null; }
  document.getElementById('btn-play').textContent = 'Play';
}

function togglePlay() {
  if (!state.anim) return;
  if (state.playing) { stopPlay(); return; }
  state.playing = true;
  document.getElementById('btn-play').textContent = 'Pause';
  const ms = Math.max(20, Math.round(1000 / Math.max(1, state.anim.fps)));
  state.playTimer = setInterval(() => {
    state.frameIdx = (state.frameIdx + 1) % state.anim.frames.length;
    renderCanvas();
    renderTimeline();
  }, ms);
}

async function saveAnim() {
  if (!state.anim) return;
  setStatus('Saving...');
  const res = await fetch('/api/animation/' + encodeURIComponent(state.anim.key), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      w: state.anim.w,
      h: state.anim.h,
      fps: Number(document.getElementById('fps-input').value) || state.anim.fps,
      palette: state.anim.palette,
      frames: state.anim.frames,
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    setStatus('Error: ' + (data.error || res.status), 'dirty');
    return;
  }
  state.dirty = false;
  const item = state.list.find(a => a.key === state.anim.key);
  if (item) item.frame_count = state.anim.frames.length;
  renderList();
  setStatus(`Saved ${state.anim.key} (${data.frame_count}f)`, 'saved');
}

function exportPngStrip() {
  if (!state.anim) return;
  const { w, h, palette, frames } = state.anim;
  const c = document.createElement('canvas');
  c.width = w * frames.length;
  c.height = h;
  const g = c.getContext('2d');
  frames.forEach((f, fi) => {
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const idx = f[y * w + x];
        if (idx >= 0 && palette[idx]) {
          g.fillStyle = palette[idx];
          g.fillRect(fi * w + x, y, 1, 1);
        }
      }
    }
  });
  const a = document.createElement('a');
  a.href = c.toDataURL('image/png');
  a.download = `${state.anim.key}-sheet-${w}x${h}.png`;
  a.click();
}

function importPngStrip(file) {
  if (!state.anim || !file) return;
  const img = new Image();
  img.onload = () => {
    const { w, h } = state.anim;
    if (img.height !== h || img.width % w !== 0 || img.width < w) {
      alert(`Expected spritesheet height ${h} and width multiple of ${w}; got ${img.width}x${img.height}.`);
      return;
    }
    const n = img.width / w;
    const c = document.createElement('canvas');
    c.width = img.width;
    c.height = h;
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0);
    const px = g.getImageData(0, 0, img.width, h).data;

    pushUndo();
    const pal = state.anim.palette.slice();
    const mapHex = new Map(pal.map((hx, i) => [hx.toLowerCase(), i]));
    const newFrames = [];
    for (let fi = 0; fi < n; fi++) {
      const f = new Array(w * h).fill(-1);
      for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
          const off = (y * img.width + fi * w + x) * 4;
          const a = px[off + 3];
          if (a <= 128) continue;
          const hx = '#' + [px[off], px[off + 1], px[off + 2]].map(v => v.toString(16).padStart(2, '0')).join('');
          let idx = mapHex.get(hx);
          if (idx === undefined) {
            if (pal.length < 36) {
              idx = pal.length;
              pal.push(hx);
              mapHex.set(hx, idx);
            } else {
              // nearest existing palette color
              let best = 0, bestD = 1e9;
              for (let pi = 0; pi < pal.length; pi++) {
                const pr = parseInt(pal[pi].slice(1, 3), 16);
                const pg = parseInt(pal[pi].slice(3, 5), 16);
                const pb = parseInt(pal[pi].slice(5, 7), 16);
                const d = (px[off] - pr) ** 2 + (px[off + 1] - pg) ** 2 + (px[off + 2] - pb) ** 2;
                if (d < bestD) { bestD = d; best = pi; }
              }
              idx = best;
            }
          }
          f[y * w + x] = idx;
        }
      }
      newFrames.push(f);
    }
    state.anim.palette = pal;
    state.anim.frames = newFrames;
    state.frameIdx = 0;
    markDirty();
    renderAll();
  };
  img.src = URL.createObjectURL(file);
}

// Wire controls
document.getElementById('filter').addEventListener('input', renderList);
document.getElementById('tool-paint').onclick = () => setTool('paint');
document.getElementById('tool-erase').onclick = () => setTool('erase');
document.getElementById('tool-pick').onclick = () => setTool('pick');
document.getElementById('tool-fill').onclick = () => setTool('fill');
document.getElementById('btn-undo').onclick = doUndo;
document.getElementById('btn-redo').onclick = doRedo;
document.getElementById('btn-grid').onclick = (e) => { state.grid = !state.grid; e.target.classList.toggle('active', state.grid); renderCanvas(); };
document.getElementById('btn-onion').onclick = (e) => { state.onion = !state.onion; e.target.classList.toggle('active', state.onion); renderCanvas(); };
document.getElementById('btn-zoom-in').onclick = () => { state.zoom = Math.min(32, state.zoom + 2); renderCanvas(); };
document.getElementById('btn-zoom-out').onclick = () => { state.zoom = Math.max(4, state.zoom - 2); renderCanvas(); };
document.getElementById('fps-input').onchange = (e) => { if (state.anim) { state.anim.fps = Math.max(1, Number(e.target.value) || 12); markDirty(); } };
document.getElementById('btn-play').onclick = togglePlay;
document.getElementById('btn-prev').onclick = () => { if (!state.anim) return; state.frameIdx = (state.frameIdx - 1 + state.anim.frames.length) % state.anim.frames.length; renderCanvas(); renderTimeline(); };
document.getElementById('btn-next').onclick = () => { if (!state.anim) return; state.frameIdx = (state.frameIdx + 1) % state.anim.frames.length; renderCanvas(); renderTimeline(); };
document.getElementById('btn-dup').onclick = () => {
  if (!state.anim) return;
  pushUndo();
  state.anim.frames.splice(state.frameIdx + 1, 0, state.anim.frames[state.frameIdx].slice());
  state.frameIdx++;
  markDirty();
  renderAll();
};
document.getElementById('btn-blank').onclick = () => {
  if (!state.anim) return;
  pushUndo();
  state.anim.frames.splice(state.frameIdx + 1, 0, new Array(state.anim.w * state.anim.h).fill(-1));
  state.frameIdx++;
  markDirty();
  renderAll();
};
document.getElementById('btn-del').onclick = () => {
  if (!state.anim || state.anim.frames.length <= 1) return;
  pushUndo();
  state.anim.frames.splice(state.frameIdx, 1);
  state.frameIdx = Math.min(state.frameIdx, state.anim.frames.length - 1);
  markDirty();
  renderAll();
};
document.getElementById('btn-move-l').onclick = () => {
  if (!state.anim || state.frameIdx <= 0) return;
  pushUndo();
  const f = state.anim.frames.splice(state.frameIdx, 1)[0];
  state.frameIdx--;
  state.anim.frames.splice(state.frameIdx, 0, f);
  markDirty();
  renderAll();
};
document.getElementById('btn-move-r').onclick = () => {
  if (!state.anim || state.frameIdx >= state.anim.frames.length - 1) return;
  pushUndo();
  const f = state.anim.frames.splice(state.frameIdx, 1)[0];
  state.frameIdx++;
  state.anim.frames.splice(state.frameIdx, 0, f);
  markDirty();
  renderAll();
};
document.getElementById('btn-trim-before').onclick = () => {
  if (!state.anim || state.frameIdx <= 0) return;
  pushUndo();
  state.anim.frames = state.anim.frames.slice(state.frameIdx);
  state.frameIdx = 0;
  markDirty();
  renderAll();
};
document.getElementById('btn-trim-after').onclick = () => {
  if (!state.anim || state.frameIdx >= state.anim.frames.length - 1) return;
  pushUndo();
  state.anim.frames = state.anim.frames.slice(0, state.frameIdx + 1);
  markDirty();
  renderAll();
};
document.getElementById('btn-add-color').onclick = () => {
  if (!state.anim) return;
  if (state.anim.palette.length >= 36) { alert('Palette is full (36 colors max).'); return; }
  pushUndo();
  const hx = document.getElementById('color-picker').value.toLowerCase();
  state.anim.palette.push(hx);
  state.colorIdx = state.anim.palette.length - 1;
  setTool('paint');
  markDirty();
  renderPalette();
};
document.getElementById('btn-set-color').onclick = () => {
  if (!state.anim || state.colorIdx < 0) return;
  pushUndo();
  state.anim.palette[state.colorIdx] = document.getElementById('color-picker').value.toLowerCase();
  markDirty();
  renderAll();
};
document.getElementById('btn-save').onclick = saveAnim;
document.getElementById('btn-export-png').onclick = exportPngStrip;
document.getElementById('btn-import-png').onclick = () => document.getElementById('file-import').click();
document.getElementById('file-import').onchange = (e) => { importPngStrip(e.target.files[0]); e.target.value = ''; };
document.getElementById('btn-rebuild-cows').onclick = async () => {
  setStatus('Rebuilding cows...');
  const res = await fetch('/api/rebuild-cows', { method: 'POST' });
  const data = await res.json();
  if (!res.ok) setStatus('Error: ' + (data.error || res.status), 'dirty');
  else setStatus(`Rebuilt ${data.count} cowfiles`, 'saved');
};

window.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT') return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveAnim(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); if (e.shiftKey) doRedo(); else doUndo(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') { e.preventDefault(); doRedo(); return; }
  if (e.key === ' ') { e.preventDefault(); togglePlay(); }
  else if (e.key === 'b' || e.key === 'B') setTool('paint');
  else if (e.key === 'e' || e.key === 'E') setTool('erase');
  else if (e.key === 'i' || e.key === 'I') setTool('pick');
  else if (e.key === 'g' || e.key === 'G') setTool('fill');
  else if (e.key === ',' || e.key === 'ArrowLeft') document.getElementById('btn-prev').click();
  else if (e.key === '.' || e.key === 'ArrowRight') document.getElementById('btn-next').click();
});

fetchList();
</script>
</body>
</html>
"""


def make_server(json_path: Path = RIPPED_JSON, port: int = 8765) -> ThreadingHTTPServer:
    """Create a localhost-only ThreadingHTTPServer bound to 127.0.0.1."""
    file_lock = threading.Lock()

    class EditorHandler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: object) -> None:
            return

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _load_raw(self) -> Dict[str, Any]:
            return json.loads(json_path.read_text(encoding="utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                self._send_html(EDITOR_HTML)
                return

            if path == "/api/animations":
                with file_lock:
                    raw = self._load_raw()
                items = []
                for key, entry in raw.items():
                    meta = BY_SOURCE_KEY.get(key)
                    items.append({
                        "key": key,
                        "id": meta.id if meta else key.lower(),
                        "label": meta.label if meta else key,
                        "w": int(entry["w"]),
                        "h": int(entry["h"]),
                        "fps": float(entry.get("fps", 12.0)),
                        "frame_count": 1 + len(entry.get("deltas", [])),
                        "source": entry.get("source", "unknown"),
                        "category": entry.get("category", "Core"),
                    })
                items.sort(key=lambda x: x["id"])
                self._send_json(items)
                return

            if path.startswith("/api/animation/"):
                key = urllib.parse.unquote(path[len("/api/animation/") :])
                with file_lock:
                    raw = self._load_raw()
                if key not in raw:
                    self._send_json({"error": f"Unknown animation {key!r}"}, HTTPStatus.NOT_FOUND)
                    return
                entry = raw[key]
                meta = BY_SOURCE_KEY.get(key)
                self._send_json({
                    "key": key,
                    "id": meta.id if meta else key.lower(),
                    "label": meta.label if meta else key,
                    "w": int(entry["w"]),
                    "h": int(entry["h"]),
                    "fps": float(entry.get("fps", 12.0)),
                    "source": entry.get("source", "unknown"),
                    "category": entry.get("category", "Core"),
                    "palette": list(entry["palette"]),
                    "frames": decode_entry(entry),
                })
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/rebuild-cows":
                cows_dir = Path(__file__).resolve().parent.parent / "cows"
                if not cows_dir.exists():
                    self._send_json({"error": "cows/ directory not found in this installation."}, HTTPStatus.NOT_FOUND)
                    return
                from .cowsay_gen import generate_all

                load_ripped_animations.cache_clear()
                written = generate_all(cows_dir)
                self._send_json({"ok": True, "count": len(written)})
                return

            if path.startswith("/api/animation/"):
                key = urllib.parse.unquote(path[len("/api/animation/") :])
                length = int(self.headers.get("Content-Length", "0"))
                try:
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._send_json({"error": f"Invalid JSON: {exc}"}, HTTPStatus.BAD_REQUEST)
                    return

                with file_lock:
                    raw = self._load_raw()
                    if key not in raw:
                        self._send_json({"error": f"Unknown animation {key!r}"}, HTTPStatus.NOT_FOUND)
                        return
                    prev = raw[key]
                    try:
                        encoded = encode_animation(
                            w=int(payload["w"]),
                            h=int(payload["h"]),
                            fps=float(payload.get("fps", prev.get("fps", 12.0))),
                            palette=list(payload["palette"]),
                            frames=list(payload["frames"]),
                            source=str(prev.get("source", "custom")),
                            category=str(prev.get("category", "Core")),
                        )
                    except (KeyError, TypeError, ValueError) as exc:
                        self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                        return
                    raw[key] = encoded
                    _atomic_write_json(json_path, raw)
                    load_ripped_animations.cache_clear()

                self._send_json({"ok": True, "frame_count": 1 + len(encoded["deltas"])})
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    return ThreadingHTTPServer(("127.0.0.1", port), EditorHandler)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m clawd_pet.editor",
        description="Localhost web pixel-art editor for clawd_pet/ripped_animations.json.",
    )
    parser.add_argument("animation", nargs="?", default=None, help="Optional animation ID or source key to open.")
    parser.add_argument("--port", type=int, default=8765, help="Localhost port (default: 8765; 0 = auto).")
    parser.add_argument("--file", default=None, help="Path to ripped_animations.json.")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open a browser tab.")
    args = parser.parse_args(argv)

    json_path = Path(args.file).expanduser() if args.file else RIPPED_JSON
    if not json_path.exists():
        print(f"Animation file not found: {json_path}")
        return 1

    server = make_server(json_path=json_path, port=args.port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    if args.animation:
        url += f"#{urllib.parse.quote(args.animation)}"

    print(f"Clawd Pixel Editor running at {url} (Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
