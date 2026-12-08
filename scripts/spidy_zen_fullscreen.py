#!/usr/bin/env python3
"""Fullscreen the Zen video window via Hyprland, without changing focus."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.tooling.hypr import hypr_clients, set_fullscreen_state  # noqa: E402


async def main() -> int:
    clients = await hypr_clients()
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
    dispatched, confirmed, _updated, err = await set_fullscreen_state(
        2, address=address, wait_seconds=1.0
    )
    if not dispatched:
        print(f"hyprctl failed: {err}", file=sys.stderr)
        return 2
    if not confirmed:
        print("Zen fullscreen not confirmed", file=sys.stderr)
        return 3
    print("fullscreen")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
