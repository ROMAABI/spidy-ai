#!/usr/bin/env python3
"""Persistent, idle-exiting Zen BiDi session owner for Spidy's instant play.

WebDriver BiDi closes tabs created by a session when that session ends. Keeping
one session in this process means the media tab survives after the play command
replies. The daemon reuses a single tab, so repeated plays never spawn windows.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.tooling.zen import (  # noqa: E402
    DEFAULT_PORT,
    ZenBridge,
    fullscreen_context,
    play_context,
)

SOCKET = Path(os.getenv("XDG_RUNTIME_DIR", "/tmp")) / "spidy-zen.sock"
IDLE_SECONDS = 1800


class ZenSession:
    def __init__(self) -> None:
        self.bridge = ZenBridge()
        self.context = ""
        self._lock = asyncio.Lock()

    async def fullscreen(self) -> str:
        async with self._lock:
            if not self.context:
                return "no video tab"
            outcome = await fullscreen_context(self.context, DEFAULT_PORT, bridge=self.bridge)
            if outcome == "no-video":
                return "no video in tab"
            if outcome == "fullscreen":
                return "fullscreen"
            return "fullscreen not confirmed"

    async def play(self, url: str) -> str:
        async with self._lock:
            if not self.context:
                tree = await self.bridge.call("browsingContext.getTree", {}, DEFAULT_PORT)
                contexts = tree.get("contexts") or []
                usable = [
                    context for context in contexts
                    if "youtube.com/watch" in str(context.get("url") or "")
                ]
                if usable:
                    self.context = str(usable[0].get("context"))
                else:
                    created = await self.bridge.call(
                        "browsingContext.create", {"type": "tab"}, DEFAULT_PORT
                    )
                    self.context = str(created.get("context") or "")
            if not self.context:
                raise RuntimeError("Zen returned no browsing context")
            await self.bridge.call(
                "browsingContext.navigate",
                {"context": self.context, "url": url, "wait": "none"},
                DEFAULT_PORT,
            )
            return await play_context(self.context, DEFAULT_PORT, bridge=self.bridge)


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        raw = await asyncio.wait_for(reader.readline(), timeout=30)
        request = json.loads(raw or b"{}")
        if request.get("fullscreen"):
            state = await session.fullscreen()
            response = {"ok": state == "fullscreen", "status": state}
        else:
            url = str(request.get("url") or "")
            if not url.startswith("https://"):
                raise ValueError("url must be an https URL")
            status = await session.play(url)
            response = {"ok": "unmuted|playing" in status, "status": status}
    except Exception as exc:  # noqa: BLE001 - IPC boundary
        response = {"ok": False, "status": f"{type(exc).__name__}: {exc}"}
    try:
        writer.write((json.dumps(response) + "\n").encode())
        await writer.drain()
    except (ConnectionResetError, BrokenPipeError, OSError):
        pass
    finally:
        writer.close()


async def expire_idle() -> None:
    while True:
        await asyncio.sleep(30)
        if session._lock.locked() is False and server is not None:
            # A simple idle timer: reset on each accepted connection below.
            if asyncio.get_running_loop().time() - last_activity > IDLE_SECONDS:
                break
    if server is not None:
        server.close()


session = ZenSession()
server: asyncio.AbstractServer | None = None
last_activity = 0.0


async def main() -> None:
    global server, last_activity
    SOCKET.parent.mkdir(parents=True, exist_ok=True)
    if SOCKET.exists():
        try:
            SOCKET.unlink()
        except OSError:
            pass
    loop = asyncio.get_running_loop()
    last_activity = loop.time()

    async def wrapped(reader, writer):
        global last_activity
        last_activity = loop.time()
        try:
            await handle(reader, writer)
        except Exception:  # noqa: BLE001 - one bad client must not kill the daemon
            writer.close()

    server = await asyncio.start_unix_server(wrapped, path=str(SOCKET))
    try:
        await asyncio.gather(server.serve_forever(), expire_idle())
    finally:
        server.close()
        await server.wait_closed()
        SOCKET.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
