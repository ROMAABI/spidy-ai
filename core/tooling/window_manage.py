"""Manage a specific Hyprland window by exact address.

Safety: a configurable class blocklist (zen, zen-browser by default) refuses
actions on protected windows unless an explicit override flag is supplied.
"""

from __future__ import annotations

from typing import Any

from config.settings import Settings
from core.tooling.computer import _run
from core.tooling.hypr import ADDRESS_RE as _ADDRESS_RE, hypr_client, set_fullscreen_state
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    boolean_prop,
    integer_prop,
    object_schema,
    string_prop,
)

_ACTIONS = {
    "maximize": ["fullscreenstate", "1", "1"],
    "fullscreen": ["fullscreenstate", "2", "2"],
    "minimize": ["minimizewindow"],
    "move": ["movewindow"],
    "resize": ["resizewindow"],
    "move-to-workspace": ["movetoworkspace"],
    "switch-workspace": ["workspace"],
    "float-toggle": ["togglefloating"],
}
_ALWAYS_BLOCKED = frozenset({"zen", "zen-browser"})


def _blocklist(context: ToolContext) -> frozenset[str]:
    settings = context.settings or Settings.load()
    configured = getattr(settings, "window_manage_blocklist", None) or []
    return frozenset({str(item).lower() for item in configured}) | _ALWAYS_BLOCKED


async def _client(address: str) -> dict[str, Any] | None:
    return await hypr_client(address, runner=_run)


def _state(client: dict[str, Any]) -> dict[str, Any]:
    return {
        "address": client.get("address"),
        "class": client.get("class"),
        "title": client.get("title"),
        "workspace": (client.get("workspace") or {}).get("name"),
        "at": client.get("at"),
        "size": client.get("size"),
        "fullscreen": client.get("fullscreen"),
        "floating": client.get("floating"),
    }


async def window_manage(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    address = str(args.get("address") or "").strip()
    if not _ADDRESS_RE.match(address):
        return ToolResult.failure("address must be an exact window id like 0x55799fc354d0")
    action = str(args.get("action") or "").strip()
    if action not in _ACTIONS:
        return ToolResult.failure(f"action must be one of: {', '.join(sorted(_ACTIONS))}")
    override = bool(args.get("override", False))

    client = await _client(address)
    if client is None:
        return ToolResult.failure(f"No window found with address {address}")
    klass = str(client.get("class") or "").lower()
    if not override and klass in _blocklist(context):
        return ToolResult.failure(
            f"Refusing to manage protected window class '{klass}'. "
            "Pass override=true only with explicit user approval."
        )

    parts = list(_ACTIONS[action])
    if action == "move":
        parts += [str(args.get("x", "")), str(args.get("y", ""))]
    elif action == "resize":
        parts += [str(args.get("w", "")), str(args.get("h", ""))]
    elif action in ("move-to-workspace", "switch-workspace"):
        parts.append(str(args.get("workspace", "")))
    if any(part == "" for part in parts):
        return ToolResult.failure(f"Action '{action}' requires its numeric/string arguments")
    if action in ("move", "resize"):
        keys = ("x", "y") if action == "move" else ("w", "h")
        try:
            values = [int(args[key]) for key in keys]
        except (TypeError, ValueError):
            return ToolResult.failure(f"{', '.join(keys)} must be integers")
        if any(value < (1 if action == "resize" else 0) for value in values):
            return ToolResult.failure(
                "w and h must be positive" if action == "resize" else "x and y must be non-negative"
            )

    if action in ("maximize", "fullscreen"):
        target_state = 1 if action == "maximize" else 2
        dispatched, _confirmed, updated, detail = await set_fullscreen_state(
            target_state,
            address=address,
            wait_seconds=0.0,
            runner=_run,
            client_getter=_client,
            timeout=20,
        )
        if not dispatched:
            return ToolResult.failure(f"hyprctl dispatch {action} failed: {detail}")
        return ToolResult.success(
            f"{action} applied to {address}", state=_state(updated or client), dispatch=detail
        )

    command = ["hyprctl", "dispatch", *parts]
    if action != "switch-workspace":
        command.append(f"address:{address}")
    code, out, err = await _run(command, timeout=20)
    if code:
        return ToolResult.failure(f"hyprctl dispatch {action} failed: {err or out}")
    updated = await _client(address) or client
    return ToolResult.success(
        f"{action} applied to {address}", state=_state(updated), dispatch=out
    )


def window_manage_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="window_manage",
            description="Maximize/minimize/move/resize/float or change workspace of an exact Hyprland window address.",
            parameters=object_schema(
                {
                    "address": string_prop("Exact 0x window address"),
                    "action": string_prop(
                        "maximize | minimize | move | resize | move-to-workspace | switch-workspace | fullscreen | float-toggle",
                        enum=sorted(_ACTIONS),
                    ),
                    "x": integer_prop("Physical x for move"),
                    "y": integer_prop("Physical y for move"),
                    "w": integer_prop("Width for resize"),
                    "h": integer_prop("Height for resize"),
                    "workspace": string_prop("Workspace name/id"),
                    "override": boolean_prop("Explicit approval to manage a blocked class"),
                }
            ),
            handler=window_manage,
            permission="gui",
        )
    ]


__all__ = ["window_manage", "window_manage_tools", "_ALWAYS_BLOCKED"]
