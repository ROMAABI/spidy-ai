"""PulseAudio/PipeWire control via pactl, with explicit confirmation guards."""

from __future__ import annotations

import re
from typing import Any

from core.tooling.computer import _run
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    boolean_prop,
    integer_prop,
    object_schema,
    string_prop,
)

_ACTIONS = (
    "get_volume", "set_volume", "mute", "unmute", "toggle_mute",
    "list_sinks", "list_sources", "set_default_sink", "set_default_source",
    "list_streams", "set_stream_volume",
)
_INDEX_RE = re.compile(r"^\d+$")
_MEETING_HINTS = ("firefox", "zen", "chromium", "chrome", "zoom", "teams", "meet", "browser")


def _clamp(value: Any, maximum: int) -> int:
    return max(0, min(int(value), maximum))


def _target(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if _INDEX_RE.match(text):
        return text
    if not re.match(r"^[A-Za-z0-9._\-@]+$", text):
        return ""
    return text


async def _devices(kind: str) -> list[str]:
    code, out, _ = await _run(["pactl", "list", "short", kind], timeout=15)
    if code:
        return []
    return [line.split("\t")[1] for line in out.splitlines() if "\t" in line]


async def _streams(kind: str = "sink-inputs") -> list[str]:
    code, out, _ = await _run(["pactl", "list", "short", kind], timeout=15)
    if code:
        return []
    return [line.split("\t")[1] for line in out.splitlines() if "\t" in line]


async def _stream_owner(stream: str) -> str:
    kind = "sink-inputs"
    code, out, _ = await _run(["pactl", "list", kind], timeout=15)
    if code:
        return ""
    for block in out.split("Sink Input #"):
        if not block.strip():
            continue
        if block.splitlines()[0].strip() == stream or block.startswith(stream + "\n"):
            match = re.search(r'application\.name\s*=\s*"([^"]+)"', block)
            return (match.group(1) if match else "").lower()
    return ""


async def audio(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    action = str(args.get("action") or "").strip()
    if action not in _ACTIONS:
        return ToolResult.failure(f"action must be one of: {', '.join(_ACTIONS)}")
    maximum = 100
    settings = context.settings
    if settings is not None:
        maximum = _clamp(getattr(settings, "audio_max_volume", 100), 100)
    confirm = bool(args.get("confirm", False))
    device = _target(args.get("device"))
    stream = _target(args.get("stream"))

    if action in ("list_sinks", "list_sources", "list_streams"):
        kind = {
            "list_sinks": "sinks", "list_sources": "sources", "list_streams": "sink-inputs"
        }[action]
        items = await _devices(kind) if kind != "sink-inputs" else await _streams()
        return ToolResult.success("\n".join(items) or "(none)", items=items)

    if action == "get_volume":
        if not device:
            return ToolResult.failure("device is required")
        code, out, err = await _run(["pactl", "get-sink-volume", device], timeout=15)
        if code:
            code, out, err = await _run(["pactl", "get-source-volume", device], timeout=15)
        return ToolResult.success(out.strip(), device=device) if not code else ToolResult.failure(f"pactl failed: {err or out}")

    if action in ("set_default_sink", "set_default_source"):
        if not device:
            return ToolResult.failure("device is required")
        if not confirm:
            return ToolResult.failure(
                "Changing the default device may interrupt an active call. Pass confirm=true to proceed."
            )
        option = "set-default-sink" if action == "set_default_sink" else "set-default-source"
        code, out, err = await _run(["pactl", option, device], timeout=15)
        return ToolResult.success(f"Default device set to {device}") if not code else ToolResult.failure(f"pactl failed: {err or out}")

    if action == "set_stream_volume":
        if not stream:
            return ToolResult.failure("stream is required")
        owner = await _stream_owner(stream)
        if any(hint in owner for hint in _MEETING_HINTS) and not confirm:
            return ToolResult.failure(
                f"Stream '{stream}' belongs to '{owner}' (browser/meeting app). "
                "Changing it may interrupt a call. Pass confirm=true to proceed."
            )
        percent = _clamp(args.get("volume", 0), maximum)
        code, out, err = await _run(["pactl", "set-sink-input-volume", stream, f"{percent}%"], timeout=15)
        return ToolResult.success(f"Stream {stream} volume {percent}%") if not code else ToolResult.failure(f"pactl failed: {err or out}")

    if not device:
        return ToolResult.failure("device is required")
    option = {
        "set_volume": "set-sink-volume",
        "mute": "set-sink-mute",
        "unmute": "set-sink-mute",
        "toggle_mute": "set-sink-mute",
    }[action]
    if action == "set_volume":
        value = f"{_clamp(args.get('volume', 0), maximum)}%"
    else:
        value = {"mute": "1", "unmute": "0", "toggle_mute": "toggle"}[action]
    code, out, err = await _run(["pactl", option, device, value], timeout=15)
    if code:
        option = option.replace("sink", "source")
        code, out, err = await _run(["pactl", option, device, value], timeout=15)
    if code:
        return ToolResult.failure(f"pactl failed: {err or out}")
    code, out, _ = await _run(["pactl", "get-sink-volume", device], timeout=15)
    return ToolResult.success(f"{action} applied to {device}", state=out.strip() if not code else "")


def audio_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="audio",
            description="Read or change PulseAudio sink/source/stream volume and mute state with confirmation guards.",
            parameters=object_schema(
                {
                    "action": string_prop("get_volume | set_volume | mute | unmute | toggle_mute | list_sinks | list_sources | set_default_sink | set_default_source | list_streams | set_stream_volume", enum=list(_ACTIONS)),
                    "device": string_prop("Exact sink/source name or index"),
                    "stream": string_prop("Exact sink-input index"),
                    "volume": integer_prop("Volume percent, clamped 0-100"),
                    "confirm": boolean_prop("Explicit approval for default-device or meeting-stream changes"),
                }
            ),
            handler=audio,
            permission="gui",
        )
    ]


__all__ = ["audio", "audio_tools", "_clamp", "_target"]
