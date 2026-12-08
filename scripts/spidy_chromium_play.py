#!/usr/bin/env python3
"""Open a website in Spidy's controlled Chromium and start its media.

Usage: spidy_chromium_play.py "play asta edit on youtube"
       spidy_chromium_play.py "https://..."
Uses the persistent Playwright MCP bridge from core/tooling/browser.py.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.tooling.browser import browser_call  # noqa: E402
from utils.paths import state_dir  # noqa: E402

PLAY = """() => {
  const media = document.querySelector('video, audio');
  if (!media) return 'no-media';
  media.muted = false;
  media.volume = 1;
  const attempt = media.play();
  if (attempt && typeof attempt.catch === 'function') attempt.catch(() => {});
  return media.paused ? 'paused' : 'playing';
}"""

CHECK = "() => Boolean(document.querySelector('video, audio'))"
TITLE = "() => document.title"
FIRST_VIDEO = """() => {
  const link = document.querySelector(
    'ytd-video-renderer a[href*="watch?v="], a#video-title, a[href*="/watch?v="]'
  );
  return link ? link.href : '';
}"""
_RESULT_RE = re.compile(r"### Result\s*\n(.+?)(?:\n###|\Z)", re.S)
_YTDLP_TIMEOUT = 25


def result_value(raw: str) -> str:
    """Unwrap the Playwright MCP text envelope to the tool's real return value."""
    match = _RESULT_RE.search(raw or "")
    text = (match.group(1) if match else raw or "").strip()
    return text.strip('"').strip()


def _cache_path() -> Path:
    return state_dir() / "media-urls.json"


def cache_read() -> dict[str, str]:
    try:
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def cache_write(key: str, url: str) -> None:
    data = cache_read()
    data[key] = url
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
    except OSError:
        pass


def clean_query(target: str) -> str:
    query = re.sub(r"^(play|watch|open)\s+", "", target.strip(), flags=re.I)
    query = re.sub(r"\s+(on|in)\s+(youtube|yt|spotify|soundcloud)\s*$", "", query, flags=re.I)
    return query.strip()


def yt_dlp_lookup(query: str) -> str | None:
    """Ask yt-dlp for the first match. Returns None instead of hanging."""
    try:
        proc = subprocess.run(
            [
                "yt-dlp", "--no-warnings", "--no-playlist", "--skip-download",
                "--print", "%(title)s\t%(webpage_url)s", f"ytsearch5:{query}",
            ],
            capture_output=True,
            text=True,
            timeout=_YTDLP_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (proc.stdout or "").strip().splitlines()
    for line in lines:
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        title, url = parts[0].strip(), parts[1].strip()
        lowered = title.lower()
        if "live" in lowered or "news" in lowered or not url.startswith("http"):
            continue
        return url
    return None


def _safe_lookup(query: str) -> str | None:
    """yt-dlp must never break playback, whatever it does."""
    try:
        return yt_dlp_lookup(query)
    except Exception:  # noqa: BLE001 - lookup is best effort
        return None


async def select_newest_tab() -> None:
    """Make the most recently opened tab the active one for the MCP session."""
    raw = await browser_call("browser_tabs", {"action": "list"})
    indices = [int(item) for item in re.findall(r"^- (\d+):", raw or "", re.M)]
    if indices:
        await browser_call("browser_tabs", {"action": "select", "index": max(indices)})


async def resolve_in_browser(query: str) -> str | None:
    """Resolve via YouTube's own search page — works when yt-dlp is blocked."""
    search = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    await browser_call("browser_tabs", {"action": "new", "url": search})
    await select_newest_tab()
    for _ in range(20):
        await asyncio.sleep(1)
        try:
            link = result_value(await browser_call("browser_evaluate", {"function": FIRST_VIDEO}))
        except Exception:  # noqa: BLE001 - page may still be loading
            continue
        if link.startswith("http"):
            return link
    return None


async def resolve_playback_url(target: str) -> tuple[str, str]:
    """Resolve what to play. Returns (url, how-it-was-resolved)."""
    raw = target.strip()
    if re.match(r"^https?://", raw, re.I):
        return raw, "direct url"

    lowered = raw.lower()
    if "youtube" in lowered or "youtu.be" in lowered:
        query = clean_query(raw)
        key = f"youtube:{query.lower()}"
        cached = cache_read().get(key)
        if cached:
            return cached, "cache"
        url = _safe_lookup(query)
        if url:
            cache_write(key, url)
            return url, "yt-dlp"
        url = await resolve_in_browser(query)
        if url:
            cache_write(key, url)
            return url, "browser search"
        raise RuntimeError(
            f"could not resolve '{query}' on YouTube: yt-dlp and browser search both failed"
        )
    if "spotify" in lowered:
        query = clean_query(raw)
        return "https://open.spotify.com/search/" + quote_plus(query), "spotify search"
    if "soundcloud" in lowered:
        query = clean_query(raw)
        return "https://soundcloud.com/search?q=" + quote_plus(query), "soundcloud search"
    return "https://duckduckgo.com/?q=" + quote_plus(raw), "web search"


def resolve_url(target: str) -> str:
    """Synchronous best-effort resolution (kept for simple callers)."""
    raw = target.strip()
    if re.match(r"^https?://", raw, re.I):
        return raw
    lowered = raw.lower()
    if "youtube" in lowered or "youtu.be" in lowered:
        query = clean_query(raw)
        cached = cache_read().get(f"youtube:{query.lower()}")
        if cached:
            return cached
        found = _safe_lookup(query)
        if found:
            cache_write(f"youtube:{query.lower()}", found)
            return found
        return "https://www.youtube.com/results?search_query=" + quote_plus(query)
    if "spotify" in lowered:
        return "https://open.spotify.com/search/" + quote_plus(clean_query(raw))
    if "soundcloud" in lowered:
        return "https://soundcloud.com/search?q=" + quote_plus(clean_query(raw))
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
    try:
        url, how = await resolve_playback_url(target)
    except Exception as exc:  # noqa: BLE001
        print(f"Could not resolve '{target}': {exc}", file=sys.stderr)
        return 3
    try:
        # Always use a dedicated tab: the user's current page stays untouched and
        # the media tab is unambiguous even when other tabs are open.
        await browser_call("browser_tabs", {"action": "new", "url": url})
        await select_newest_tab()
        result = await wait_for_media()
        if result not in ("playing", "clicked play"):
            print(f"playback did not start ({result}) for {url}", file=sys.stderr)
            return 1
        title = result_value(await browser_call("browser_evaluate", {"function": TITLE}))
        print(f"{result} — {title} ({how})" if title else f"{result} ({how})")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Chromium playback failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
