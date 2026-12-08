"""Latest live screen keyframe (vision) or OCR/diff fallback for the agent."""

from __future__ import annotations

from typing import Any

from core.screen.watcher import screen_watcher
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    integer_prop,
    object_schema,
)


async def get_screen_state(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    seconds = max(1, int(args.get("seconds", 10) or 10))
    vision = bool(context.extras.get("vision", True))
    summary = await screen_watcher.describe(seconds)
    parts = [
        f"Watcher active={summary['active']} paused={summary['paused']}",
        f"Changed frames in window: {summary['changed']}",
    ]
    if vision and summary.get("latest"):
        parts.append("[latest keyframe attached as image]")
        return ToolResult.success(
            "\n".join(parts),
            image=summary["latest"],
            earlier=summary.get("earlier", []),
            **{k: v for k, v in summary.items() if k not in ("latest", "earlier")},
        )
    text = await screen_watcher.ocr_latest()
    parts.append("OCR: " + (text[:2000] or "(no readable text)"))
    return ToolResult.success("\n".join(parts), ocr=text, **summary)


def get_screen_state_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="get_screen_state",
            description="Latest live screen keyframe plus a summary of what changed, or OCR text when the model has no vision.",
            parameters=object_schema({"seconds": integer_prop("Window of recent history in seconds")}),
            handler=get_screen_state,
            permission="gui",
        )
    ]


__all__ = ["get_screen_state", "get_screen_state_tools"]
