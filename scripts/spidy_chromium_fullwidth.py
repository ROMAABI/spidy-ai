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
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from core.tooling.browser import browser_call  # noqa: E402
from core.tooling.hypr import (  # noqa: E402
    hypr_active_window,
    hypr_clients,
    run_hypr,
    set_fullscreen_state,
)
from spidy_chromium_play import (  # noqa: E402
    resolve_playback_url,
    result_value,
    select_newest_tab,
    wait_for_media,
)

STATE = """() => {
  const v = document.querySelector('video');
  if (!v) return 'no-video';
  return (v.paused ? 'paused' : 'playing') + ' | ' + document.title;
}"""


def _active_class(window: Any) -> str:
    return str((window or {}).get("class") or "").lower()


async def focus_chromium() -> tuple[bool, str]:
    """Focus the Chromium client by address, then verify it is active."""
    clients = await hypr_clients()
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

    # hl.dsp.focus(...) only builds a dispatcher; hl.dispatch(...) executes it.
    await run_hypr(
        [
            "hyprctl",
            "eval",
            f"hl.dispatch(hl.dsp.focus({{window='address:{address}'}}))",
        ],
        timeout=10,
    )
    active = await hypr_active_window()
    if "chromium" in _active_class(active):
        return True, str(address)
    return False, f"Chromium could not be focused (active: {_active_class(active) or 'unknown'})"


async def maximize_active(fullscreen: bool = False) -> dict[str, Any]:
    """Set the active window to maximized (state 1) or fullscreen (state 2)."""
    state = 2 if fullscreen else 1
    _ok, _confirmed, raw_window, _detail = await set_fullscreen_state(
        state, address=None, wait_seconds=0.5
    )
    window = raw_window or {}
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
    how = "current tab"
    if not only:
        url, how = await resolve_playback_url(target)
        await browser_call("browser_tabs", {"action": "new", "url": url})
        await select_newest_tab()
        playback = await wait_for_media()
        if playback != "playing":
            print(f"playback did not start ({playback}) for {url}", file=sys.stderr)
            return 1

    focused, detail = await focus_chromium()
    if not focused:
        print(f"Fullwidth not attempted: {detail}", file=sys.stderr)
        return 2

    window = await maximize_active(fullscreen)
    expected = 2 if fullscreen else 1
    if "chromium" not in str(window.get("class") or "").lower() or int(
        window.get("fullscreen") or 0
    ) != expected:
        print(f"Fullwidth not verified: {window}", file=sys.stderr)
        return 3

    media = result_value(await browser_call("browser_evaluate", {"function": STATE}))
    print(
        json.dumps(
            {
                "playback": playback,
                "resolved": how,
                "mode": "fullscreen" if fullscreen else "fullwidth",
                "window": window,
                "media": media,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
