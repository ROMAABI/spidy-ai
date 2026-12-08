#!/usr/bin/env python3
"""Play media in the user's Zen browser only — no Chromium fallback.

The persistent Zen session daemon keeps the media tab alive after this command
exits and reuses one tab instead of opening new windows.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from spidy_chromium_play import cache_read, cache_write, yt_dlp_lookup  # noqa: E402

SOCKET = Path(os.getenv("XDG_RUNTIME_DIR", "/tmp")) / "spidy-zen.sock"
DAEMON = HERE / "spidy_zen_session.py"


def resolve(query: str) -> str:
    key = f"youtube:{query.lower()}"
    cached = cache_read().get(key)
    if cached:
        return cached
    url = yt_dlp_lookup(query)
    if url:
        cache_write(key, url)
        return url
    raise RuntimeError(
        f"Could not resolve '{query}' without a browser search. "
        "yt-dlp is unavailable; no Chromium fallback will be used."
    )


def _daemon_running() -> bool:
    return subprocess.run(
        ["pgrep", "-f", "spidy_zen_session.py"],
        capture_output=True,
    ).returncode == 0


async def ensure_daemon() -> None:
    if _daemon_running() and SOCKET.exists():
        return
    if SOCKET.exists():
        SOCKET.unlink(missing_ok=True)
    log_path = Path(os.getenv("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "spidy" / "zen-session.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "ab")
    await asyncio.create_subprocess_exec(
        "setsid", sys.executable, str(DAEMON),
        stdout=log, stderr=log,
        start_new_session=True,
    )
    for _ in range(30):
        if SOCKET.exists():
            return
        await asyncio.sleep(0.5)
    raise RuntimeError("Zen session daemon did not start")


async def send(payload: dict) -> dict:
    reader, writer = await asyncio.open_unix_connection(str(SOCKET))
    try:
        writer.write((json.dumps(payload) + "\n").encode())
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout=120)
        return json.loads(raw or b"{}")
    finally:
        writer.close()
        await writer.wait_closed()


def format_status(status: str) -> str:
    """Turn raw BiDi state into one short human sentence."""
    title = status.split("|", 3)[-1].strip() if "|" in status else status
    title = re.sub(r"^\(\d+\)\s*", "", title)
    return title[:90]


async def main() -> int:
    args = [arg for arg in sys.argv[1:] if arg != "--fullscreen"]
    fullscreen = "--fullscreen" in sys.argv[1:]
    query = " ".join(args).strip()
    if not query and not fullscreen:
        print("A target is required", file=sys.stderr)
        return 1
    try:
        await ensure_daemon()
        payload = {"fullscreen": True} if fullscreen else {"url": resolve(query)}
        try:
            response = await send(payload)
        except (ConnectionError, OSError):
            # Stale daemon: drop it and retry once with a fresh BiDi session.
            subprocess.run(["pkill", "-f", "spidy_zen_session.py"], capture_output=True)
            SOCKET.unlink(missing_ok=True)
            await ensure_daemon()
            response = await send(payload)
    except Exception as exc:  # noqa: BLE001
        print(f"Zen playback failed: {exc}", file=sys.stderr)
        return 2
    if not response.get("ok"):
        print(f"Zen playback failed: {response.get('status')}", file=sys.stderr)
        return 1
    print(format_status(str(response.get("status") or "")))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
