"""Write text or a PNG image to the Wayland clipboard."""

from __future__ import annotations

import asyncio
from typing import Any

from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    object_schema,
    string_prop,
)


async def clipboard_write(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    text = args.get("text")
    path = str(args.get("path") or "").strip()
    if text is None and not path:
        return ToolResult.failure("Provide 'text' or 'path'")

    if text is not None:
        data = str(text).encode("utf-8")
        content_type = "UTF8_STRING"
    else:
        try:
            source = context.resolve(path, must_exist=True)
        except (ValueError, OSError) as exc:
            return ToolResult.failure(str(exc))
        data = source.read_bytes()
        content_type = "image/png"

    try:
        proc = await asyncio.create_subprocess_exec(
            "wl-copy", "--type", content_type,
            stdin=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await asyncio.wait_for(proc.communicate(data), timeout=30)
    except (OSError, asyncio.TimeoutError) as exc:
        return ToolResult.failure(f"wl-copy failed: {exc}")
    if proc.returncode:
        return ToolResult.failure(f"wl-copy failed: {err.decode(errors='replace').strip()}")
    return ToolResult.success(f"Clipboard set ({content_type}, {len(data)} bytes)")


def clipboard_write_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="clipboard_write",
            description="Copy text or a workspace PNG image to the Wayland clipboard.",
            parameters=object_schema(
                {
                    "text": string_prop("Text to copy"),
                    "path": string_prop("Workspace PNG path to copy as image"),
                }
            ),
            handler=clipboard_write,
            permission="gui",
        )
    ]


__all__ = ["clipboard_write", "clipboard_write_tools"]
