"""Desktop-control tools: keyboard/mouse (ydotool), windows (hyprctl), processes, screenshots.

These turn Spidy from a terminal-only agent into an operator of the running
desktop. All commands are built as argument lists, never shell strings, so
model-supplied text cannot be interpreted as shell syntax.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
from typing import Any

from core.tooling.hypr import ADDRESS_RE as _ADDRESS_RE
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    integer_prop,
    object_schema,
    string_prop,
)

_KEY_RE = re.compile(r"^[0-9:\s,+-]+$")
_SIGNALS = {"HUP": signal.SIGHUP, "INT": signal.SIGINT, "TERM": signal.SIGTERM, "KILL": signal.SIGKILL}


async def _run(args: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        out, err = await proc.communicate()
        return 124, out.decode(errors="replace"), "command timed out"
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace").strip(),
        err.decode("utf-8", errors="replace").strip(),
    )


def _result(code: int, out: str, err: str, label: str) -> ToolResult:
    text = out or ("(no output)" if code == 0 else "")
    if err:
        text = f"{text}\n[stderr] {err}".strip()
    if code and code != 0:
        return ToolResult.failure(f"{label} exited {code}: {err or text}")
    return ToolResult.success(text)


async def gui_key(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    keys = str(args.get("keys") or "").strip()
    if not keys or not _KEY_RE.match(keys):
        return ToolResult.failure(
            "keys must be raw Linux keycode pairs, e.g. '28:1 28:0' (Enter)"
        )
    code, out, err = await _run(["ydotool", "key", *keys.split()])
    return _result(code, out, err, "ydotool key")


async def gui_type(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    text = str(args.get("text") or "")
    if not text:
        return ToolResult.failure("text is required")
    code, out, err = await _run(["ydotool", "type", "--", text])
    return _result(code, out, err, "ydotool type")


async def gui_mouse(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        x, y = int(args.get("x")), int(args.get("y"))
    except (TypeError, ValueError):
        return ToolResult.failure("x and y must be integers")
    # ydotool's absolute coordinate space is half of the physical screen.
    tx, ty = int(x * 0.5), int(y * 0.5)
    code, out, err = await _run(
        ["ydotool", "mousemove", "--absolute", "--", str(tx), str(ty)]
    )
    return _result(code, out, err, "ydotool mousemove")


async def gui_click(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        button = int(args.get("button", 0))
    except (TypeError, ValueError):
        return ToolResult.failure("button must be an integer (0=left, 1=right, 2=middle)")
    if button < 0 or button > 16:
        return ToolResult.failure("button must be between 0 and 16")
    code, out, err = await _run(["ydotool", "click", str(button)])
    return _result(code, out, err, "ydotool click")


async def gui_screenshot(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    raw = str(args.get("path") or "screenshots/desktop.png")
    try:
        path = context.resolve(raw)
    except ValueError as exc:
        return ToolResult.failure(str(exc))
    path.parent.mkdir(parents=True, exist_ok=True)
    code, out, err = await _run(["grim", str(path)], timeout=20)
    if code:
        return ToolResult.failure(f"grim exited {code}: {err or out}")
    size = path.stat().st_size if path.exists() else 0
    return ToolResult.success(
        f"Screenshot saved to {context.relative(path)} ({size} bytes)",
        path=str(path),
        bytes=size,
    )


async def window_list(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    code, out, err = await _run(["hyprctl", "-j", "clients"])
    if code:
        return ToolResult.failure(f"hyprctl exited {code}: {err or out}")
    try:
        clients = json.loads(out)
    except json.JSONDecodeError:
        return ToolResult.failure("hyprctl returned invalid JSON")
    lines = []
    for client in clients if isinstance(clients, list) else []:
        if not isinstance(client, dict):
            continue
        address = str(client.get("address") or "")
        klass = str((client.get("class") or "").strip())
        title = str(client.get("title") or "").strip()
        workspace = str((client.get("workspace") or {}).get("name") or "")
        lines.append(f"{address}  [{workspace}] {klass}: {title}")
    return ToolResult.success("\n".join(lines) or "No windows found.")


async def window_focus(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    address = str(args.get("address") or "").strip()
    if not _ADDRESS_RE.match(address):
        return ToolResult.failure("address must be a window id like 0x5630ff309fa0")
    # Hyprland's Lua CLI: hl.dsp.focus(...) only *builds* a dispatcher; it must
    # be passed to hl.dispatch(...) to actually move focus. Verify afterwards.
    code, out, err = await _run(
        [
            "hyprctl",
            "eval",
            f"hl.dispatch(hl.dsp.focus({{window='address:{address}'}}))",
        ],
    )
    if code:
        return _result(code, out, err, "hyprctl focus")
    active_code, active_out, _ = await _run(["hyprctl", "-j", "activewindow"])
    try:
        active = json.loads(active_out) if active_code == 0 else {}
    except json.JSONDecodeError:
        active = {}
    if str(active.get("address") or "").lower() != address.lower():
        return ToolResult.failure(f"Focus dispatch ran but active window is {active.get('class') or 'unknown'}")
    return ToolResult.success(f"Focused {address} ({active.get('class') or 'window'})")


async def window_close(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    address = str(args.get("address") or "").strip()
    if not _ADDRESS_RE.match(address):
        return ToolResult.failure("address must be a window id like 0x5630ff309fa0")
    code, out, err = await _run(["hyprctl", "dispatch", "closewindow", f"address:{address}"])
    return _result(code, out, err, "hyprctl closewindow")


async def process_list(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    code, out, err = await _run(["ps", "-eo", "pid,ppid,comm,args", "--sort=-pid"])
    if code:
        return ToolResult.failure(f"ps exited {code}: {err or out}")
    needle = str(args.get("filter") or "").lower()
    lines = out.splitlines()
    if needle:
        lines = [line for line in lines if needle in line.lower()]
    try:
        limit = max(1, min(int(args.get("limit", 120)), 400))
    except (TypeError, ValueError):
        limit = 120
    return ToolResult.success("\n".join(lines[:limit]) or "No matching processes.")


async def process_signal(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        pid = int(args.get("pid"))
    except (TypeError, ValueError):
        return ToolResult.failure("pid must be an integer")
    if pid <= 1 or pid == os.getpid():
        return ToolResult.failure("refusing to signal PID 0/1 or Spidy itself")
    name = str(args.get("signal") or "TERM").upper()
    if name not in _SIGNALS:
        return ToolResult.failure("signal must be HUP, INT, TERM, or KILL")
    try:
        os.kill(pid, _SIGNALS[name])
    except ProcessLookupError:
        return ToolResult.failure(f"PID {pid} does not exist")
    except PermissionError as exc:
        return ToolResult.failure(str(exc))
    return ToolResult.success(f"Sent {name} to PID {pid}.")


async def system_info(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    parts = []
    for label, command in (
        ("kernel", ["uname", "-a"]),
        ("uptime", ["uptime"]),
        ("memory", ["free", "-h"]),
        ("disk", ["df", "-h", "/"]),
    ):
        code, out, err = await _run(command)
        parts.append(f"[{label}]\n{out or err}".strip())
    return ToolResult.success("\n\n".join(parts))


def computer_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="gui_key",
            description="Press raw Linux keycodes through ydotool, e.g. keys='28:1 28:0' presses Enter.",
            parameters=object_schema(
                {"keys": string_prop("Keycode pairs like '28:1 28:0'")}, ["keys"]
            ),
            handler=gui_key,
            permission="gui",
        ),
        ToolSpec(
            name="gui_type",
            description="Type text into the focused desktop application via ydotool.",
            parameters=object_schema({"text": string_prop("Text to type")}, ["text"]),
            handler=gui_type,
            permission="gui",
        ),
        ToolSpec(
            name="gui_mouse",
            description="Move the mouse to PHYSICAL pixel coordinates (converted to ydotool half-scale).",
            parameters=object_schema(
                {
                    "x": integer_prop("Physical X pixel"),
                    "y": integer_prop("Physical Y pixel"),
                },
                ["x", "y"],
            ),
            handler=gui_mouse,
            permission="gui",
        ),
        ToolSpec(
            name="gui_click",
            description="Click a mouse button: 0=left, 1=right, 2=middle.",
            parameters=object_schema(
                {"button": integer_prop("Button number (0 left, 1 right, 2 middle)")}
            ),
            handler=gui_click,
            permission="gui",
        ),
        ToolSpec(
            name="gui_screenshot",
            description="Capture the whole desktop with grim and save a PNG inside the workspace.",
            parameters=object_schema(
                {"path": string_prop("Workspace-relative PNG path (default screenshots/desktop.png)")}
            ),
            handler=gui_screenshot,
            permission="gui",
        ),
        ToolSpec(
            name="window_list",
            description="List open Hyprland windows (desktop windows only, NOT browser tabs). Use browser_tabs for browser tabs.",
            parameters=object_schema({}),
            handler=window_list,
            permission="gui",
        ),
        ToolSpec(
            name="window_focus",
            description="Focus an existing Hyprland window by its 0x address from window_list.",
            parameters=object_schema(
                {"address": string_prop("Window address, e.g. 0x5630ff309fa0")}, ["address"]
            ),
            handler=window_focus,
            permission="gui",
        ),
        ToolSpec(
            name="window_close",
            description="Close an existing Hyprland window by address. Prefer asking before closing user apps.",
            parameters=object_schema(
                {"address": string_prop("Window address, e.g. 0x5630ff309fa0")}, ["address"]
            ),
            handler=window_close,
            permission="gui",
        ),
        ToolSpec(
            name="process_list",
            description="List running processes (pid, parent, command), optionally filtered.",
            parameters=object_schema(
                {
                    "filter": string_prop("Case-insensitive substring filter"),
                    "limit": integer_prop("Max lines (default 120, max 400)"),
                }
            ),
            handler=process_list,
            permission="read",
        ),
        ToolSpec(
            name="process_signal",
            description="Send HUP, INT, TERM, or KILL to a PID. Confirm with the user before killing apps.",
            parameters=object_schema(
                {
                    "pid": integer_prop("Process id"),
                    "signal": string_prop("HUP, INT, TERM (default), or KILL"),
                },
                ["pid"],
            ),
            handler=process_signal,
            permission="bash",
        ),
        ToolSpec(
            name="system_info",
            description="Read kernel, uptime, memory, and disk information from the live machine.",
            parameters=object_schema({}),
            handler=system_info,
            permission="read",
        ),
    ]


__all__ = ["computer_tools"]
