#!/usr/bin/env python3
"""Open a website in Spidy's controlled Chromium and start its media.

Usage: spidy_chromium_play.py "play asta edit on youtube"
       spidy_chromium_play.py "https://..."
Uses the persistent Playwright MCP bridge from core/tooling/browser.py.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.tooling.browser import browser_call  # noqa: E402

PLAY = """() => {
  const media = document.querySelector('video, audio');
  if (!media) return 'no-media';
  media.muted = false;
  const attempt = media.play();
  if (attempt && typeof attempt.catch === 'function') attempt.catch(() => {});
  return media.paused ? 'paused' : 'playing';
}"""

CHECK = "() => Boolean(document.querySelector('video, audio'))"
_RESULT_RE = re.compile(r"### Result\s*\n(.+?)(?:\n###|\Z)", re.S)


def result_value(raw: str) -> str:
    """Unwrap the Playwright MCP text envelope to the tool's real return value."""
    match = _RESULT_RE.search(raw or "")
    text = (match.group(1) if match else raw or "").strip()
    return text.strip('"').strip()


def resolve_url(target: str) -> str:
    raw = target.strip()
    if re.match(r"^https?://", raw, re.I):
        return raw
    lowered = raw.lower()
    if "youtube" in lowered or "youtu.be" in lowered:
        query = re.sub(r"^(play|watch|open)\s+", "", raw, flags=re.I)
        query = re.sub(r"\s+(on|in)\s+(youtube|yt)\s*$", "", query, flags=re.I)
        import subprocess

        found = subprocess.run(
            [
                "yt-dlp", "--no-warnings", "--no-playlist", "--skip-download",
                "--print", "webpage_url", f"ytsearch1:{query}",
            ],
            capture_output=True,
            text=True,
            timeout=90,
        ).stdout.strip().splitlines()
        if found:
            return found[0]
        return "https://www.youtube.com/results?search_query=" + quote_plus(query)
    if "spotify" in lowered:
        query = re.sub(r"^(play|open)\s+", "", raw, flags=re.I)
        query = re.sub(r"\s+(on|in)\s+spotify\s*$", "", query, flags=re.I)
        return "https://open.spotify.com/search/" + quote_plus(query)
    if "soundcloud" in lowered:
        query = re.sub(r"^(play|open)\s+", "", raw, flags=re.I)
        query = re.sub(r"\s+(on|in)\s+soundcloud\s*$", "", query, flags=re.I)
        return "https://soundcloud.com/search?q=" + quote_plus(query)
    return "https://duckduckgo.com/?q=" + quote_plus(raw)


async def wait_for_media() -> str:
    for _ in range(25):
        try:
            result = result_value(await browser_call("browser_evaluate", {"function": CHECK}))
            if result.lower() == "true":
                return result_value(
                    await browser_call("browser_evaluate", {"function": PLAY})
                )
        except Exception:
            pass
        await asyncio.sleep(1)
    return "no-media"


async def main() -> int:
    target = " ".join(sys.argv[1:]).strip()
    if not target:
        print("A target is required", file=sys.stderr)
        return 1
    url = resolve_url(target)
    try:
        tabs = await browser_call("browser_tabs", {"action": "list"})
        if "0:" not in tabs:
            await browser_call("browser_tabs", {"action": "new", "url": url})
        else:
            await browser_call("browser_navigate", {"url": url})
        result = await wait_for_media()
        print(result)
        return 0 if result in ("playing", "clicked play") else 1
    except Exception as exc:  # noqa: BLE001
        print(f"Chromium playback failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
