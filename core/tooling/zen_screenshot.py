"""Passively capture the Zen browser window with grim, without changing focus."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from core.tooling.computer import _run
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    object_schema,
    string_prop,
)

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]+$")


async def zen_screenshot(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Read-only: geometry lookup + grim capture. No focus, input or state change."""
    address = str(args.get("address") or "").strip()
    if address and not _ADDRESS_RE.match(address):
        return ToolResult.failure("address must be an exact 0x window id")

    code, out, err = await _run(["hyprctl", "-j", "clients"], timeout=15)
    if code:
        return ToolResult.failure(f"hyprctl clients failed: {err or out}")
    try:
        clients = json.loads(out)
    except ValueError:
        return ToolResult.failure("Could not parse hyprctl client list")

    matches = [
        client
        for client in clients
        if "zen" in str(client.get("class") or "").lower()
        and (not address or str(client.get("address") or "").lower() == address.lower())
    ]
    if not matches:
        return ToolResult.failure("No Zen window matched (pass an exact address if several)")
    if len(matches) > 1 and not address:
        return ToolResult.failure("Several Zen windows found — pass an exact address")
    client = matches[0]
    at, size = client.get("at"), client.get("size")
    if not isinstance(at, list) or not isinstance(size, list) or len(at) < 2 or len(size) < 2:
        return ToolResult.failure("Zen window has no usable geometry")

    raw = str(args.get("path") or "").strip()
    if not raw:
        raw = f"screenshots/zen-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        target = context.resolve(raw)
    except (ValueError, OSError) as exc:
        return ToolResult.failure(str(exc))
    target.parent.mkdir(parents=True, exist_ok=True)

    geometry = f"{at[0]},{at[1]} {size[0]}x{size[1]}"
    code, out, err = await _run(["grim", "-g", geometry, str(target)], timeout=60)
    if code:
        return ToolResult.failure(f"grim failed: {err or out}")
    return ToolResult.success(
        f"Zen window captured to {target}",
        path=str(target),
        address=client.get("address"),
        geometry=geometry,
    )


def zen_screenshot_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="zen_screenshot",
            description="Capture the Zen window by geometry with grim; read-only, never changes focus.",
            parameters=object_schema({"address": string_prop("Exact Zen window address")}),
            handler=zen_screenshot,
            permission="gui",
        )
    ]


__all__ = ["zen_screenshot", "zen_screenshot_tools"]
