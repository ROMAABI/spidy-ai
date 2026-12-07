#!/usr/bin/env python3
"""Play a video song in Spidy's Chromium and maximize the window full-width.

Usage:
  spidy_chromium_fullwidth.py "play dracula on youtube"
  spidy_chromium_fullwidth.py --only          # full-width the current video
  spidy_chromium_fullwidth.py --fullscreen ... # true fullscreen instead of maximized

Observe -> act -> verify at every step. Never maximize a window that was not
confirmed to be Chromium. Uses the persistent Playwright MCP bridge from
core/tooling/browser.py and the same URL resolution as spidy_chromium_play.py.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from core.tooling.browser import browser_call  # noqa: E402
from spidy_chromium_play import resolve_url, wait_for_media  # noqa: E402

STATE = """() => {
  const v = document.querySelector('video');
  if (!v) return 'no-video';
  return (v.paused ? 'paused' : 'playing') + ' | ' + document.title;
}"""


def _hypr_json(command: str) -> Any:
    try:
        proc = subprocess.run(
            ["hyprctl", "-j", command], capture_output=True, text=True, timeout=10
        )
        return json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _active_class(window: Any) -> str:
    return str((window or {}).get("class") or "").lower()


def focus_chromium() -> tuple[bool, str]:
    """Focus the Chromium client by address, verify, then fall back to Alt+Tab."""
    clients = _hypr_json("clients") or []
    address = next(
        (
            client.get("address")
            for client in clients
            if "chromium" in str(client.get("class") or "").lower()
        ),
        None,
    )
    if not address:
        return False, "no Chromium window found"

    subprocess.run(
        ["hyprctl", "eval", f"hl.dsp.focus({{window='address:{address}'}})"],
        capture_output=True,
        timeout=10,
    )
    active = _hypr_json("activewindow")
    if "chromium" in _active_class(active):
        return True, address

    # On this Hyprland build the focus eval sometimes reports ok without moving
    # focus. Alt+Tab through ydotool is the verified fallback — check each step.
    env = os.environ.copy()
    env.setdefault("YDOTOOL_SOCKET", "/run/user/1000/.ydotool_socket")
    for _ in range(3):
        subprocess.run(
            ["ydotool", "key", "56:1", "55:1", "55:0", "56:0"],
            env=env,
            capture_output=True,
            timeout=10,
        )
        active = _hypr_json("activewindow")
        if "chromium" in _active_class(active):
            return True, address
    return False, "Chromium could not be focused"


def maximize_active(fullscreen: bool = False) -> dict[str, Any]:
    """Set the active window to maximized (state 1) or fullscreen (state 2)."""
    state = 2 if fullscreen else 1
    expression = (
        "local w=hl.get_active_window(); "
        f"hl.dispatch(hl.dsp.window.fullscreen_state("
        f"{{internal={state}, client={state}, window=w}}))"
    )
    subprocess.run(["hyprctl", "eval", expression], capture_output=True, timeout=10)
    time.sleep(0.5)
    window = _hypr_json("activewindow") or {}
    return {
        "address": window.get("address"),
        "class": window.get("class"),
        "at": window.get("at"),
        "size": window.get("size"),
        "fullscreen": window.get("fullscreen"),
    }


async def main() -> int:
    args = sys.argv[1:]
    only = "--only" in args
    fullscreen = "--fullscreen" in args
    args = [arg for arg in args if arg not in ("--only", "--fullscreen")]
    target = " ".join(args).strip()
    if not only and not target:
        print("A target is required (or use --only)", file=sys.stderr)
        return 1

    playback = "current"
    if not only:
        url = resolve_url(target)
        tabs = await browser_call("browser_tabs", {"action": "list"})
        if "0:" not in tabs:
            await browser_call("browser_tabs", {"action": "new", "url": url})
        else:
            await browser_call("browser_navigate", {"url": url})
        playback = await wait_for_media()
        if playback != "playing":
            print(f"Playback not verified: {playback}", file=sys.stderr)
            return 1

    focused, detail = focus_chromium()
    if not focused:
        print(f"Fullwidth not attempted: {detail}", file=sys.stderr)
        return 2

    window = maximize_active(fullscreen)
    expected = 2 if fullscreen else 1
    if "chromium" not in str(window.get("class") or "").lower() or int(
        window.get("fullscreen") or 0
    ) != expected:
        print(f"Fullwidth not verified: {window}", file=sys.stderr)
        return 3

    media = await browser_call("browser_evaluate", {"function": STATE})
    print(
        json.dumps(
            {
                "playback": playback,
                "mode": "fullscreen" if fullscreen else "fullwidth",
                "window": window,
                "media": media.strip(),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
