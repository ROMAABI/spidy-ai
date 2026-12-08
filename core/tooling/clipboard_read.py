"""Read text or image data from the Wayland clipboard (read-only)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from core.tooling.computer import _result, _run
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    object_schema,
    string_prop,
)


async def clipboard_read(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    kind = str(args.get("kind") or "text").lower()
    if kind == "text":
        code, out, err = await _run(["wl-paste", "--no-newline"], timeout=15)
        return _result(code, out, err, "wl-paste")
    if kind == "image":
        raw = str(args.get("path") or "").strip()
        if not raw:
            raw = f"screenshots/clipboard-{datetime.now():%Y%m%d-%H%M%S}.png"
        try:
            target = context.resolve(raw)
        except (ValueError, OSError) as exc:
            return ToolResult.failure(str(exc))
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = await asyncio_create_subprocess(["wl-paste", "--type", "image/png"], target)
        except OSError as exc:
            return ToolResult.failure(f"wl-paste image read failed: {exc}")
        if proc:
            return proc
        return ToolResult.success(f"Image saved to {target}", path=str(target))
    return ToolResult.failure("kind must be 'text' or 'image'")


async def asyncio_create_subprocess(command: list[str], target: Path) -> ToolResult | None:
    import asyncio

    proc = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await asyncio.wait_for(proc.communicate(), timeout=30)
    if proc.returncode:
        return ToolResult.failure(
            f"wl-paste image read failed: {err.decode(errors='replace').strip()}"
        )
    if not out:
        return ToolResult.failure("Clipboard has no image/png content")
    target.write_bytes(out)
    return None


def clipboard_read_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="clipboard_read",
            description="Read text or save a PNG image from the Wayland clipboard.",
            parameters=object_schema(
                {
                    "kind": string_prop("text | image", enum=["text", "image"]),
                    "path": string_prop("Workspace path for image output"),
                }
            ),
            handler=clipboard_read,
            permission="gui",
        )
    ]


__all__ = ["clipboard_read", "clipboard_read_tools"]
