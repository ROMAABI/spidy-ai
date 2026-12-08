"""Task-scoped live screen watcher.

Frames live only in a memory ring buffer: nothing is written to disk. The
watcher starts lazily on the first screen-related tool call of a task and
stops when the last active task ends.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageChops

SCREEN_TOOLS = ("gui_", "browser_", "window_", "zen_")


@dataclass
class Frame:
    captured: float
    jpeg: bytes
    changed: bool
    ocr: str = ""

    def data_uri(self) -> str:
        return "data:image/jpeg;base64," + base64.b64encode(self.jpeg).decode("ascii")


class ScreenWatcher:
    def __init__(self) -> None:
        self._tasks: dict[str, float] = {}
        self._frames: deque[Frame] = deque(maxlen=10)
        self._task: asyncio.Task[None] | None = None
        self._settings: Any = None
        self._last_hash: tuple[int, ...] | None = None
        self._last_image: Image.Image | None = None
        self._paused = False
        self._lock = asyncio.Lock()

    def configure(self, settings: Any) -> None:
        self._settings = settings
        frames = getattr(settings, "screen_watcher_seconds", 10)
        fps = max(0.2, float(getattr(settings, "screen_watcher_fps", 2)))
        self._frames = deque(maxlen=max(2, int(frames * fps)))

    @property
    def active(self) -> bool:
        return bool(self._tasks) and self._task is not None

    @property
    def paused(self) -> bool:
        return self._paused

    def note_tool_call(self, tool: str, task_id: str) -> None:
        if not tool.startswith(SCREEN_TOOLS):
            return
        enabled = getattr(self._settings, "screen_watcher_enabled", True) if self._settings else True
        if not enabled:
            return
        if task_id not in self._tasks:
            self._tasks[task_id] = time.monotonic()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._capture_loop())
            self._task.add_done_callback(self._on_capture_done)

    def release_task(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)
        if not self._tasks:
            self.stop()

    def release_all(self) -> None:
        self._tasks.clear()
        self.stop()

    def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
        self._frames.clear()
        self._last_hash = None
        self._last_image = None
        self._paused = False

    @staticmethod
    def _on_capture_done(task: asyncio.Task[None]) -> None:
        exc = task.exception() if not task.cancelled() else None
        if exc is not None:
            # A failed watcher must never break the agent task.
            pass

    async def _monitor_geometry(self) -> str | None:
        proc = await asyncio.create_subprocess_exec(
            "hyprctl", "monitors", "-j",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
        try:
            monitors = json.loads(out)
        except ValueError:
            return None
        override = str(getattr(self._settings, "screen_watcher_monitor", "") or "")
        chosen = next((m for m in monitors if m.get("name") == override), None)
        if chosen is None:
            chosen = next((m for m in monitors if m.get("focused")), monitors[0] if monitors else None)
        if not chosen:
            return None
        x, y = chosen.get("x", 0), chosen.get("y", 0)
        w, h = chosen.get("width", 0), chosen.get("height", 0)
        return f"{int(x)},{int(y)} {int(w)}x{int(h)}"

    async def _is_blocked(self) -> bool:
        proc = await asyncio.create_subprocess_exec(
            "hyprctl", "-j", "activewindow",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
        try:
            window = json.loads(out)
        except ValueError:
            return False
        title_class = f"{window.get('class', '')} {window.get('title', '')}".lower()
        blocklist = getattr(self._settings, "screen_watcher_blocklist", []) or []
        return any(str(item).lower() in title_class for item in blocklist)

    @staticmethod
    def _hash(image: Image.Image) -> tuple[int, ...]:
        small = image.convert("L").resize((8, 8))
        pixels = list(small.getdata())
        average = sum(pixels) / len(pixels)
        return tuple(1 if pixel > average else 0 for pixel in pixels)

    async def _capture(self, geometry: str | None) -> Frame | None:
        max_width = int(getattr(self._settings, "screen_watcher_max_width", 1280))
        command = ["grim"]
        if geometry:
            command += ["-g", geometry]
            try:
                width = int(geometry.split()[1].split("x")[0])
                scale = min(1.0, max_width / max(1, width))
                command += ["-s", str(round(scale, 4))]
            except (ValueError, IndexError):
                pass
        command += ["-t", "jpeg", "-q", "70", "/dev/stdout"]
        proc = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        data, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        if proc.returncode or not data:
            return None
        image = Image.open(io.BytesIO(data)).convert("RGB")
        max_width = int(getattr(self._settings, "screen_watcher_max_width", 1280))
        if image.width > max_width:
            ratio = max_width / image.width
            image = image.resize((max_width, max(1, int(image.height * ratio))))
        digest = self._hash(image)
        changed = digest != self._last_hash
        if changed and self._last_image is not None and self._last_image.size == image.size:
            diff = ImageChops.difference(self._last_image, image).convert("L")
            changed = sum(1 for value in diff.getdata() if value > 18) > diff.width * diff.height * 0.005
        self._last_hash, self._last_image = digest, image
        if image.width <= max_width and data[:2] == b"\xff\xd8":
            jpeg = data  # grim already produced a correctly sized JPEG
        else:
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=70)
            jpeg = buffer.getvalue()
        return Frame(captured=time.monotonic(), jpeg=jpeg, changed=changed)

    async def _capture_loop(self) -> None:
        fps = float(getattr(self._settings, "screen_watcher_fps", 2)) if self._settings else 2
        interval = 1 / max(0.2, fps)
        timeout = int(getattr(self._settings, "screen_watcher_task_timeout", 600)) if self._settings else 600
        while self._tasks:
            now = time.monotonic()
            expired = [task for task, started in self._tasks.items() if now - started > timeout]
            for task in expired:
                self._tasks.pop(task, None)
            if not self._tasks:
                break
            try:
                self._paused = await self._is_blocked()
                if not self._paused:
                    frame = await self._capture(await self._monitor_geometry())
                    if frame is not None:
                        self._frames.append(frame)
            except Exception:  # noqa: BLE001 - watcher is best effort
                pass
            await asyncio.sleep(interval)

    async def latest(self, count: int = 3) -> list[Frame]:
        frames = [frame for frame in reversed(self._frames) if frame.changed]
        return frames[: max(1, count)]

    async def wait_settle(self, quiet_ms: int = 300, limit: float = 2.0) -> Frame | None:
        """Wait until frames stop changing, then return the fresh keyframe."""
        if not self.active:
            return None
        deadline = time.monotonic() + limit
        last = None
        while time.monotonic() < deadline:
            frame = await self._capture(await self._monitor_geometry())
            if frame is not None:
                self._frames.append(frame)
                if not frame.changed and last is not None:
                    return frame
                last = frame
            await asyncio.sleep(quiet_ms / 1000)
        return last

    async def describe(self, seconds: int = 10) -> dict[str, Any]:
        frames = await self.latest(3)
        summary = {
            "active": self.active,
            "paused": self._paused,
            "frames": len(frames),
            "window_seconds": seconds,
            "changed": [round(frame.captured, 2) for frame in frames],
        }
        if frames:
            summary["latest"] = frames[0].data_uri()
            summary["earlier"] = [frame.data_uri() for frame in frames[1:3]]
        else:
            summary["latest"] = ""
        return summary

    async def ocr_latest(self) -> str:
        frames = await self.latest(1)
        if not frames:
            return ""
        proc = await asyncio.create_subprocess_exec(
            "tesseract", "stdin", "stdout", "-l", "eng",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(frames[0].jpeg), timeout=60)
        return out.decode(errors="replace").strip()


screen_watcher = ScreenWatcher()
