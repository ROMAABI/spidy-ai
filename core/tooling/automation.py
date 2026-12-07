"""Agent tools for Nod-style scheduled automations."""

from __future__ import annotations

import json
from typing import Any

from core import automation
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    object_schema,
    string_prop,
)


async def list_automations(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    items = automation.all_automations()
    if not items:
        return ToolResult.success("No automations are configured.")
    lines = [
        f"{item.id} | {item.name} | trigger={json.dumps(item.trigger)} | "
        f"steps={len(item.steps)} | enabled={item.enabled}"
        for item in items
    ]
    return ToolResult.success("\n".join(lines), count=len(items))


async def create_automation(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    name = str(args.get("name") or "").strip()
    trigger_raw = str(args.get("trigger") or "").strip()
    steps_raw = str(args.get("steps") or "[]").strip()
    if not name or not trigger_raw:
        return ToolResult.failure("name and trigger are required")
    try:
        trigger = json.loads(trigger_raw)
        steps = json.loads(steps_raw)
    except json.JSONDecodeError as exc:
        return ToolResult.failure(f"invalid JSON: {exc}")
    if not isinstance(trigger, dict) or not isinstance(steps, list):
        return ToolResult.failure("trigger must be an object and steps an array")
    item = automation.Automation(
        name=name,
        trigger=trigger,
        steps=steps,
        approved=bool(args.get("approved", True)),
    )
    automation.save_automation(item)
    return ToolResult.success(
        f"Created automation {item.id}: {name} (trigger {trigger})",
        id=item.id,
    )


async def run_automation_tool(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    automation_id = str(args.get("id") or "").strip()
    item = next(
        (entry for entry in automation.all_automations() if entry.id == automation_id),
        None,
    )
    if item is None:
        return ToolResult.failure(f"Unknown automation '{automation_id}'")
    outputs = await automation.run_automation(item)
    return ToolResult.success("\n".join(outputs) or "No step output")


async def remove_automation_tool(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    automation_id = str(args.get("id") or "").strip()
    removed = automation.remove_automation(automation_id)
    return ToolResult.success(
        f"Removed automation {automation_id}" if removed else "No such automation",
        removed=removed,
    )


def automation_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="automation_list",
            description="List scheduled automations with triggers and steps.",
            parameters=object_schema({}),
            handler=list_automations,
            permission="read",
        ),
        ToolSpec(
            name="automation_create",
            description=(
                "Create a scheduled automation. trigger JSON examples: {\"every\":\"30m\"} "
                "or {\"cron\":\"0 9 * * *\"}. steps JSON example: "
                "[{\"kind\":\"shell\",\"command\":\"date\"},{\"kind\":\"notify\",\"message\":\"done\"}]. "
                "Step kinds: shell, webfetch, notify, tts."
            ),
            parameters=object_schema(
                {
                    "name": string_prop("Automation name"),
                    "trigger": string_prop("JSON trigger object"),
                    "steps": string_prop("JSON array of steps"),
                },
                ["name", "trigger"],
            ),
            handler=create_automation,
            permission="edit",
        ),
        ToolSpec(
            name="automation_run",
            description="Run an automation now by id.",
            parameters=object_schema({"id": string_prop("Automation id")}, ["id"]),
            handler=run_automation_tool,
            permission="bash",
        ),
        ToolSpec(
            name="automation_remove",
            description="Delete an automation by id.",
            parameters=object_schema({"id": string_prop("Automation id")}, ["id"]),
            handler=remove_automation_tool,
            permission="edit",
        ),
    ]


__all__ = ["automation_tools"]
