#!/usr/bin/env python3
"""Start video/audio in an existing Zen tab via Firefox DevTools protocol.

Usage: spidy_zen_play.py [url_fragment]
Requires Zen's DevTools server on 127.0.0.1:6000.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.tooling.zen import list_tabs  # noqa: E402

EXPRESSION = """(function(){
  const candidates = [
    document.querySelector('video'),
    document.querySelector('audio'),
    document.querySelector('[aria-label*="Play" i]'),
    document.querySelector('button[title*="Play" i]')
  ];
  for (const el of candidates) {
    if (!el) continue;
    if (typeof el.play === 'function') {
      el.muted = false;
      const p = el.play();
      if (p && typeof p.catch === 'function') p.catch(function(){});
      if (!el.paused) return 'playing';
    } else if (typeof el.click === 'function') {
      el.click();
      return 'clicked play';
    }
  }
  return 'no media control found';
})()"""


async def main() -> int:
    fragment = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        tabs = await list_tabs(6000)
    except Exception as exc:  # noqa: BLE001
        print(f"RDP unavailable: {exc}", file=sys.stderr)
        return 2
    target = None
    for tab in tabs:
        url = tab.get("url", "")
        if fragment and fragment in url:
            target = tab
            break
        if not fragment and url.startswith("http"):
            target = tab
            break
    if target is None:
        print("No matching tab found in Zen", file=sys.stderr)
        return 1

    import websockets

    socket = None
    for url in ("ws://127.0.0.1:6000/devtools/browser", "ws://127.0.0.1:6000/devtools/browser/root"):
        try:
            socket = await websockets.connect(url, open_timeout=5)
            break
        except Exception:
            continue
    if socket is None:
        print("Could not open RDP socket", file=sys.stderr)
        return 2

    async def request(payload: dict) -> dict:
        await socket.send(json.dumps(payload))
        for _ in range(20):
            message = json.loads(await asyncio.wait_for(socket.recv(), timeout=15))
            if (
                message.get("from") == payload.get("to")
                or "error" in message
                or "threadActor" in message
                or "result" in message
            ):
                return message
        return {}

    try:
        attach = await request({"to": target["actor"], "type": "attach"})
        thread = attach.get("threadActor")
        if not thread:
            print(f"Attach failed: {attach}", file=sys.stderr)
            return 1
        reply = await request(
            {"to": thread, "type": "evaluate", "expression": EXPRESSION}
        )
        print(json.dumps(reply, ensure_ascii=False))
        return 0
    finally:
        await socket.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
