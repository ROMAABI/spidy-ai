#!/usr/bin/env python3
"""Play media in the user's Zen browser; fall back to Chromium if Zen fails.

Usage: spidy_zen_play.py "play asta edit on youtube"
       spidy_zen_play.py "https://..."
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from core.tooling import ToolContext  # noqa: E402
from core.tooling.zen import zen_play  # noqa: E402
from spidy_chromium_play import resolve_playback_url  # noqa: E402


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

    result = await zen_play(ToolContext(root=Path.home()), {"url": url})
    if result.ok:
        print(f"{result.output} ({how})")
        return 0

    # Zen is the primary browser; Chromium is the fallback when it is closed or
    # its BiDi session cannot be established.
    print(f"Zen unavailable ({result.output}); using Chromium fallback", file=sys.stderr)
    fallback = HERE / "spidy_chromium_play.py"
    proc = await asyncio.create_subprocess_exec(sys.executable, str(fallback), url)
    return await proc.wait()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
