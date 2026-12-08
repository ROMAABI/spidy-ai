"""Temporary screen recording tool — nothing is kept unless explicitly asked."""

from __future__ import annotations

from typing import Any

from core.screen.record import screen_recorder
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    boolean_prop,
    object_schema,
    string_prop,
)


async def screen_record(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    action = str(args.get("action") or "status").lower()
    if action not in ("start", "stop", "status"):
        return ToolResult.failure("action must be start | stop | status")
    available, hint = screen_recorder.available()
    if not available:
        return ToolResult.failure(hint)
    task_id = str(context.extras.get("task_id") or "default")
    if action == "status":
        return ToolResult.success(f"Recording status: {await screen_recorder.status()}")
    if action == "start":
        output = await screen_recorder.start(
            task_id,
            monitor=str(args.get("monitor") or ""),
            window=str(args.get("window") or ""),
            audio=bool(args.get("audio", False)),
        )
        return ToolResult.failure(output) if output.startswith(("Missing", "Recording already")) else ToolResult.success(output)
    output = await screen_recorder.stop(keep=bool(args.get("keep", False)))
    if output.startswith(("Missing", "No recording", "gsr-cli")):
        return ToolResult.failure(output)
    return ToolResult.success(output, kept=bool(args.get("keep", False)), task_id=task_id)


def screen_record_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="screen_record",
            description="Start/stop/status a temporary screen recording; files are deleted at task end unless keep=true.",
            parameters=object_schema(
                {
                    "action": string_prop("start | stop | status", enum=["start", "stop", "status"]),
                    "monitor": string_prop("Optional monitor override"),
                    "window": string_prop("Optional exact window id to record instead of the monitor"),
                    "audio": boolean_prop("Record audio (default off)"),
                    "keep": boolean_prop("Keep the file at stop (default false)"),
                }
            ),
            handler=screen_record,
            permission="gui",
        )
    ]


__all__ = ["screen_record", "screen_record_tools"]
