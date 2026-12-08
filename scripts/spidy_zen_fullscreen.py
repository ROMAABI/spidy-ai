#!/usr/bin/env python3
"""Fullscreen the Zen video window via Hyprland, without changing focus."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any


async def _clients() -> list[dict[str, Any]]:
    proc = await asyncio.create_subprocess_exec(
        "hyprctl", "-j", "clients",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
    try:
        data = json.loads(out)
    except ValueError:
        return []
    return [item for item in data if isinstance(item, dict)]


async def main() -> int:
    clients = await _clients()
    zen = [
        client for client in clients
        if "zen" in str(client.get("class") or "").lower()
    ]
    if not zen:
        print("No Zen window found", file=sys.stderr)
        return 1
    media = [
        client for client in zen
        if any(hint in str(client.get("title") or "").lower() for hint in ("youtube", "video", "reel"))
    ]
    if not media:
        print("No video playing in Zen", file=sys.stderr)
        return 1
    target = media[-1]
    address = str(target.get("address") or "")
    expression = (
        f"local w=hl.get_window('address:{address}'); "
        "hl.dispatch(hl.dsp.window.fullscreen_state({internal=2, client=2, window=w}))"
    )
    proc = await asyncio.create_subprocess_exec(
        "hyprctl", "eval", expression,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(), timeout=10)
    if proc.returncode:
        print(f"hyprctl failed: {err.decode(errors='replace').strip()}", file=sys.stderr)
        return 2
    await asyncio.sleep(1)
    after = await _clients()
    current = next(
        (client for client in after if str(client.get("address") or "").lower() == address.lower()),
        None,
    )
    if not current or int(current.get("fullscreen") or 0) != 2:
        print("Zen fullscreen not confirmed", file=sys.stderr)
        return 3
    print("fullscreen")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
