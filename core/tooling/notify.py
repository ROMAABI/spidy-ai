"""Desktop notifications with sanitised arguments and a rate limit."""

from __future__ import annotations

import time
from collections import deque
from typing import Any

from core.tooling.computer import _run
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    integer_prop,
    object_schema,
    string_prop,
)

_URGENCIES = ("low", "normal", "critical")
_recent: deque[float] = deque()


def _clean(value: Any, limit: int = 500) -> str:
    text = str(value or "").replace("\x00", "").strip()
    return text[:limit]


async def notify(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = _clean(args.get("title"), 200)
    body = _clean(args.get("body"), 1000)
    if not title:
        return ToolResult.failure("title is required")
    urgency = str(args.get("urgency") or "normal").lower()
    if urgency not in _URGENCIES:
        return ToolResult.failure(f"urgency must be one of: {', '.join(_URGENCIES)}")
    limit = 5
    if context.settings is not None:
        limit = max(1, int(getattr(context.settings, "notify_max_per_minute", 5)))
    now = time.monotonic()
    while _recent and now - _recent[0] > 60:
        _recent.popleft()
    if len(_recent) >= limit:
        return ToolResult.failure(f"Rate limit reached ({limit} notifications per minute)")

    command = ["notify-send", "-u", urgency]
    icon = _clean(args.get("icon"), 200)
    if icon:
        command += ["-i", icon]
    timeout = args.get("timeout")
    if timeout is not None:
        try:
            command += ["-t", str(max(0, min(int(timeout), 600000)))]
        except (TypeError, ValueError):
            return ToolResult.failure("timeout must be an integer in milliseconds")
    command += [title, body]

    code, out, err = await _run(command, timeout=15)
    if code:
        return ToolResult.failure(f"notify-send failed: {err or out}")
    _recent.append(now)
    return ToolResult.success(f"Notification sent: {title}")


def notify_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="notify",
            description="Send a rate-limited desktop notification with title, body, urgency, icon and timeout.",
            parameters=object_schema(
                {
                    "title": string_prop("Notification title"),
                    "body": string_prop("Notification body"),
                    "urgency": string_prop("low | normal | critical", enum=list(_URGENCIES)),
                    "icon": string_prop("Optional icon name or path"),
                    "timeout": integer_prop("Optional timeout in milliseconds"),
                }
            ),
            handler=notify,
            permission="gui",
        )
    ]


__all__ = ["notify", "notify_tools", "_recent"]
