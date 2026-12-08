"""Extract text from an image with tesseract, or from a fresh grim screenshot."""

from __future__ import annotations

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

_REGION_RE = re.compile(r"^\d+,\d+,\d+,\d+$")


async def ocr(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    raw = str(args.get("path") or "").strip()
    region = str(args.get("region") or "").strip()
    if region and not _REGION_RE.match(region):
        return ToolResult.failure("region must be 'x,y,w,h' in physical pixels")

    if raw:
        try:
            source = context.resolve(raw, must_exist=True)
        except (ValueError, OSError) as exc:
            return ToolResult.failure(str(exc))
    else:
        source = context.resolve(
            f"screenshots/ocr-{datetime.now():%Y%m%d-%H%M%S}.png"
        )
        source.parent.mkdir(parents=True, exist_ok=True)
        x, y, w, h = region.split(",")
        geometry = ["-g", f"{x},{y} {w}x{h}"] if region else []
        code, out, err = await _run(["grim", *geometry, str(source)], timeout=30)
        if code:
            return ToolResult.failure(f"grim failed: {err or out}")

    code, out, err = await _run(
        ["tesseract", str(source), "stdout", "-l", "eng"], timeout=120
    )
    if code:
        if "not found" in err.lower() or code == 127:
            return ToolResult.failure(
                "tesseract is not installed. Run: sudo pacman -S --needed tesseract tesseract-data-eng"
            )
        if "eng.traineddata" in err:
            return ToolResult.failure(
                "tesseract-data-eng is missing. Run: sudo pacman -S --needed tesseract-data-eng"
            )
        return ToolResult.failure(f"tesseract failed: {err or out}")
    return ToolResult.success(out.strip(), path=str(source), region=region)


def ocr_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="ocr",
            description="Extract text from a workspace image or a fresh screenshot using tesseract.",
            parameters=object_schema(
                {
                    "path": string_prop("Workspace image path; omit for a fresh screenshot"),
                    "region": string_prop("Optional screenshot region as x,y,w,h"),
                }
            ),
            handler=ocr,
            permission="read",
        )
    ]


__all__ = ["ocr", "ocr_tools"]
