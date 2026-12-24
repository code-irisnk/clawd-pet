"""Zero-dependency stdio MCP server for Clawd Pet.

Allows coding agents (Claude Code, Cursor, Codex, OpenBot, etc.) to check on
Clawd and care for it between tasks. When a live TUI holds StateLock, mutating
requests are bridged through a per-request inbox directory so Clawd reacts live
in the open terminal.

Run via:
    clawd-pet --mcp
    python3 -m clawd_pet.mcp
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, TextIO, Tuple

from . import __version__
from .pet import (
    HOOK_EVENTS,
    PetState,
    StateLock,
    StateLockedError,
    get_state_path,
    load_state,
    save_state,
)

PROTOCOL_VERSION = "2024-11-05"

CARE_ACTIONS: Tuple[str, ...] = (
    "feed_meal",
    "feed_snack",
    "clean",
    "heal",
    "pet",
    "discipline",
    "toggle_lights",
    "toggle_sitter",
    "work",
    "buy_coffee",
    "buy_soccer",
    "buy_book",
)


def inbox_dir_for(state_path: Path) -> Path:
    return state_path.parent / "mcp_inbox"


def apply_care_action(state: PetState, action: str) -> Tuple[Optional[str], str]:
    """Dispatch a care, shop, work, or toggle action onto PetState."""
    if action == "feed_meal":
        return state.feed_meal()
    if action == "feed_snack":
        return state.feed_snack()
    if action == "clean":
        return state.clean()
    if action == "heal":
        return state.give_medicine()
    if action == "pet":
        return state.pet_clawd()
    if action == "discipline":
        return state.discipline_scold()
    if action == "toggle_lights":
        return state.toggle_lights()
    if action == "toggle_sitter":
        return state.toggle_sitter()
    if action == "work":
        return state.start_work()
    if action == "buy_coffee":
        return state.buy_item("coffee")
    if action == "buy_soccer":
        return state.buy_item("soccer")
    if action == "buy_book":
        return state.buy_item("book")
    raise ValueError(f"Unknown care action: {action!r}")


def execute_request_on_state(state: PetState, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a care or hook event payload against an in-memory PetState."""
    kind = payload.get("kind")
    if kind == "care":
        action = str(payload.get("action", ""))
        if action not in CARE_ACTIONS:
            return {"ok": False, "error": f"Unknown care action: {action!r}"}
        ev, msg = apply_care_action(state, action)
        return {
            "ok": True,
            "action": action,
            "event": ev,
            "message": msg,
            "status": state.status_dict(),
        }
    if kind == "event":
        event = str(payload.get("event", ""))
        if event not in HOOK_EVENTS:
            return {"ok": False, "error": f"Unknown hook event: {event!r}"}
        applied, msg = state.apply_hook_event(event)
        ev = state.pending_reaction if applied else None
        return {
            "ok": True,
            "event_name": event,
            "applied": applied,
            "event": ev,
            "message": msg,
            "status": state.status_dict(),
        }
    return {"ok": False, "error": f"Unknown inbox request kind: {kind!r}"}


def _bridge_via_tui_inbox(state_path: Path, payload: Dict[str, Any], timeout: float = 2.0) -> Dict[str, Any]:
    """Send a mutating request to a running TUI via atomic inbox files and await its response."""
    inbox = inbox_dir_for(state_path)
    inbox.mkdir(parents=True, exist_ok=True)
    req_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
    tmp_path = inbox / f".{req_id}.tmp"
    req_path = inbox / f"{req_id}.req.json"
    res_path = inbox / f"{req_id}.res.json"

    tmp_path.write_text(json.dumps(payload), encoding="utf-8")
    tmp_path.replace(req_path)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if res_path.exists():
            try:
                result = json.loads(res_path.read_text(encoding="utf-8"))
            finally:
                try:
                    res_path.unlink(missing_ok=True)
                except OSError:
                    pass
            result["live_tui"] = True
            return result
        time.sleep(0.05)

    try:
        req_path.unlink(missing_ok=True)
    except OSError:
        pass
    return {
        "ok": False,
        "error": "A live clawd-pet TUI holds the save lock and did not answer in time.",
    }


def dispatch_mutation(
    state_path: Path,
    payload: Dict[str, Any],
    name: Optional[str] = None,
    inbox_timeout: float = 2.0,
) -> Dict[str, Any]:
    """Apply a care or event mutation directly if unlocked, else bridge to the live TUI."""
    try:
        with StateLock(state_path, timeout=0.05):
            state = load_state(path=state_path, name=name)
            result = execute_request_on_state(state, payload)
            if result.get("ok"):
                if payload.get("kind") == "care" and result.get("event"):
                    state.pending_reaction = str(result["event"])
                save_state(state, state_path)
            result["live_tui"] = False
            return result
    except StateLockedError:
        return _bridge_via_tui_inbox(state_path, payload, timeout=inbox_timeout)


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "clawd_status",
        "description": (
            "Read Clawd's current vitals, mood, stage, credits, XP, pending attention call, "
            "and state flags (sick, critical, asleep, sitter, working) without modifying save state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "clawd_care",
        "description": (
            "Perform a care, shop, work, or toggle action for Clawd (obeys normal cooldowns and "
            "refusals; bridges live to an open TUI if one is running)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": list(CARE_ACTIONS),
                    "description": "Care or shop action to perform.",
                }
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "clawd_event",
        "description": (
            "Record a coding milestone hook event so Clawd reacts and earns credits/XP "
            "(rate-limited per event type)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "event": {
                    "type": "string",
                    "enum": list(HOOK_EVENTS),
                    "description": "Milestone event name.",
                }
            },
            "required": ["event"],
            "additionalProperties": False,
        },
    },
]

RESOURCE_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "uri": "clawd://status",
        "name": "Clawd Status",
        "description": "Current read-only JSON status snapshot of Clawd Pet.",
        "mimeType": "application/json",
    }
]


class ClawdMCPServer:
    """Minimal JSON-RPC 2.0 MCP server over stdio."""

    def __init__(self, state_path: Path, name: Optional[str] = None, inbox_timeout: float = 2.0) -> None:
        self.state_path = state_path
        self.name = name
        self.inbox_timeout = inbox_timeout

    def _read_status(self) -> Dict[str, Any]:
        state = load_state(path=self.state_path, name=self.name, readonly=True)
        return state.status_dict()

    def _call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if tool_name == "clawd_status":
            data = self._read_status()
            return {
                "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                "isError": False,
            }
        if tool_name == "clawd_care":
            action = str(arguments.get("action", ""))
            if action not in CARE_ACTIONS:
                return {
                    "content": [{"type": "text", "text": f"Invalid action {action!r}. Valid: {', '.join(CARE_ACTIONS)}"}],
                    "isError": True,
                }
            res = dispatch_mutation(
                self.state_path,
                {"kind": "care", "action": action},
                name=self.name,
                inbox_timeout=self.inbox_timeout,
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, indent=2)}],
                "isError": not bool(res.get("ok")),
            }
        if tool_name == "clawd_event":
            event = str(arguments.get("event", ""))
            if event not in HOOK_EVENTS:
                return {
                    "content": [{"type": "text", "text": f"Invalid event {event!r}. Valid: {', '.join(HOOK_EVENTS)}"}],
                    "isError": True,
                }
            res = dispatch_mutation(
                self.state_path,
                {"kind": "event", "event": event},
                name=self.name,
                inbox_timeout=self.inbox_timeout,
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, indent=2)}],
                "isError": not bool(res.get("ok")),
            }
        return {
            "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}],
            "isError": True,
        }

    def handle_message(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process one JSON-RPC 2.0 request/notification. Returns None for notifications."""
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # JSON-RPC notifications have no "id" and must not receive a response.
        if req_id is None and method in ("notifications/initialized", "notifications/cancelled"):
            return None

        def ok(result: Any) -> Dict[str, Any]:
            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        def err(code: int, message: str) -> Dict[str, Any]:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

        if method == "initialize":
            client_proto = params.get("protocolVersion")
            proto = str(client_proto) if isinstance(client_proto, str) and client_proto else PROTOCOL_VERSION
            return ok(
                {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "clawd-pet", "version": __version__},
                }
            )
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": TOOL_DEFINITIONS})
        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return err(-32602, "Tool arguments must be an object.")
            return ok(self._call_tool(tool_name, arguments))
        if method == "resources/list":
            return ok({"resources": RESOURCE_DEFINITIONS})
        if method == "resources/read":
            uri = str(params.get("uri", ""))
            if uri != "clawd://status":
                return err(-32002, f"Unknown resource URI: {uri}")
            return ok(
                {
                    "contents": [
                        {
                            "uri": "clawd://status",
                            "mimeType": "application/json",
                            "text": json.dumps(self._read_status(), indent=2),
                        }
                    ]
                }
            )
        if req_id is None:
            return None
        return err(-32601, f"Method not found: {method}")

    def serve(self, inp: Optional[Iterable[str]] = None, out: Optional[TextIO] = None) -> int:
        stream_in = inp if inp is not None else sys.stdin
        stream_out = out if out is not None else sys.stdout
        for raw_line in stream_in:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                stream_out.write(json.dumps(resp) + "\n")
                stream_out.flush()
                continue
            if not isinstance(msg, dict):
                continue
            resp = self.handle_message(msg)
            if resp is not None:
                stream_out.write(json.dumps(resp) + "\n")
                stream_out.flush()
        return 0


def run_mcp_server(state_path: Optional[Path] = None, name: Optional[str] = None) -> int:
    path = state_path if state_path is not None else get_state_path()
    return ClawdMCPServer(state_path=path, name=name).serve()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(prog="clawd-pet-mcp", description="Run the Clawd Pet stdio MCP server.")
    parser.add_argument("--state", default=None, help="Path to JSON save file.")
    parser.add_argument("-n", "--name", default=None, help="Custom pet name.")
    ns = parser.parse_args()
    sp = Path(ns.state).expanduser() if ns.state else get_state_path()
    raise SystemExit(run_mcp_server(state_path=sp, name=ns.name))
