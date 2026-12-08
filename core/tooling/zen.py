"""Read the user's live Firefox/Zen tabs over Mozilla's Remote Debugging Protocol.

This is deliberately separate from the Playwright bridge: Playwright drives its
own Chromium, while this client attaches to the already-running Zen session via
the DevTools server (port 6000 by default). Nothing here injects input or changes
browser state — it only asks the root actor for ``listTabs``.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    integer_prop,
    object_schema,
)

DEFAULT_PORT = 6000


def _candidate_urls(port: int) -> list[str]:
    host = os.getenv("SPIDY_ZEN_DEBUG_HOST", "127.0.0.1")
    return [
        f"ws://{host}:{port}/devtools/browser",
        f"ws://{host}:{port}/devtools/browser/root",
    ]


async def _connect(port: int) -> Any:
    try:
        import websockets
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("the 'websockets' package is required for Zen tab access") from exc

    errors: list[str] = []
    for url in _candidate_urls(port):
        try:
            return await websockets.connect(
                url,
                open_timeout=5,
                ping_interval=None,
                max_size=4_000_000,
            )
        except Exception as exc:  # noqa: BLE001 - try the next endpoint form
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise RuntimeError(
        "Cannot reach Zen's DevTools server on port "
        f"{port}. Check that Zen is running with --start-debugger-server {port} "
        "and the remote-debugging prefs are set. Tried: " + "; ".join(errors[:2])
    )


async def list_tabs(port: int = DEFAULT_PORT) -> list[dict[str, Any]]:
    """Return real tab titles and URLs from the running Firefox/Zen session."""
    socket = await _connect(port)
    try:
        await socket.send(json.dumps({"to": "root", "type": "listTabs"}))
        for _ in range(10):
            raw = await asyncio.wait_for(socket.recv(), timeout=10)
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            tabs = message.get("tabs")
            if isinstance(tabs, list):
                return [
                    {
                        "title": str(tab.get("title") or ""),
                        "url": str(tab.get("url") or ""),
                        "actor": str(tab.get("actor") or ""),
                    }
                    for tab in tabs
                    if isinstance(tab, dict)
                ]
            if "error" in message:
                raise RuntimeError(f"Zen RDP error: {message['error']}")
    finally:
        await socket.close()
    raise RuntimeError("Zen's DevTools server did not return a tab list")


async def zen_tabs(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        port = int(args.get("port", DEFAULT_PORT))
    except (TypeError, ValueError):
        return ToolResult.failure("port must be an integer")
    try:
        tabs = await list_tabs(port)
    except Exception as exc:  # noqa: BLE001 - tool boundary
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")

    lines = [f"{index}: {tab['title']} — {tab['url']}" for index, tab in enumerate(tabs)]
    return ToolResult.success(
        "\n".join(lines) if lines else "No tabs reported by Zen.",
        count=len(tabs),
        tabs=tabs,
    )


def zen_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="zen_tabs",
            description=(
                "List the REAL tabs of the user's running Firefox/Zen browser "
                "(titles and URLs) over the DevTools server on port 6000. Use this "
                "when the user says 'in Zen' or asks about their open tabs; browser_* "
                "tools only see Spidy's separate Chromium. Requires Zen's Browser "
                "Toolbox / remote debugging to be enabled."
            ),
            parameters=object_schema(
                {"port": integer_prop("Zen DevTools port (default 6000)")}
            ),
            handler=zen_tabs,
            permission="browser",
            max_output_chars=12_000,
        )
    ]


__all__ = ["list_tabs", "zen_tools", "zen_tabs"]
