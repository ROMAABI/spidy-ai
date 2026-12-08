"""Temporary screen recordings with automatic cleanup at task end.

Nothing is kept by default. Frames/recordings are never uploaded.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

SOCKET_NAME = "gsr-screen.sock"
TEMP_DIR_NAME = "spidy-rec"


def socket_path() -> Path:
    runtime = os.getenv("XDG_RUNTIME_DIR", "/tmp")
    return Path(runtime) / SOCKET_NAME


def temp_dir() -> Path:
    runtime = os.getenv("XDG_RUNTIME_DIR", "/tmp")
    path = Path(runtime) / TEMP_DIR_NAME
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def purge_stale(max_age: int = 3600) -> int:
    """Remove recordings left behind by a crash (called at startup)."""
    removed = 0
    directory = temp_dir()
    now = time.time()
    for item in directory.glob("rec-*.mp4"):
        try:
            if now - item.stat().st_mtime > max_age:
                item.unlink()
                removed += 1
        except OSError:
            continue
    return removed


class ScreenRecorder:
    def __init__(self) -> None:
        self._files: dict[str, list[Path]] = {}

    @staticmethod
    def available() -> tuple[bool, str]:
        missing = [name for name in ("gpu-screen-recorder", "gsr-cli") if not shutil.which(name)]
        if missing:
            return False, f"Missing {', '.join(missing)}. Install with: yay -S gpu-screen-recorder"
        return True, ""

    async def status(self) -> str:
        proc = await asyncio.create_subprocess_exec(
            "gsr-cli", "-ipc", str(socket_path()), "status",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=15)
        text = (out or err).decode(errors="replace").strip()
        if proc.returncode and "not running" not in text.lower():
            return f"unknown ({text})"
        return text or "not running"

    async def _monitor(self, override: str = "") -> str:
        if override:
            return override
        proc = await asyncio.create_subprocess_exec(
            "hyprctl", "monitors", "-j",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
        try:
            monitors = json.loads(out)
        except ValueError:
            return "focused"
        chosen = next((m for m in monitors if m.get("focused")), monitors[0] if monitors else None)
        return str(chosen.get("name") or "focused") if chosen else "focused"

    async def start(self, task_id: str, *, monitor: str = "", window: str = "", audio: bool = False) -> str:
        available, hint = self.available()
        if not available:
            return hint
        state = await self.status()
        if state == "running":
            return "Recording already running"
        sock = socket_path()
        if sock.exists() and state != "running":
            try:
                sock.unlink()
            except OSError:
                pass
        target = window or await self._monitor(monitor)
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
        output = temp_dir() / f"rec-{stamp}.mp4"
        command = [
            "setsid", "gpu-screen-recorder",
            "-w", target, "-f", "60", "-o", str(output), "-ipc", str(sock),
        ]
        if audio:
            command += ["-a", "default"]
        await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
        )
        self._files.setdefault(task_id, []).append(output)
        await asyncio.sleep(2)
        return f"Recording started: {output} (target={target}, audio={'on' if audio else 'off'})"

    async def stop(self, *, keep: bool = False) -> str:
        available, hint = self.available()
        if not available:
            return hint
        state = await self.status()
        if state != "running":
            return f"No recording running (status={state})"
        proc = await asyncio.create_subprocess_exec(
            "gsr-cli", "-ipc", str(socket_path()), "stop",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
        text = (out or err).decode(errors="replace").strip()
        if proc.returncode:
            return f"gsr-cli stop failed: {text}"
        return text or "Recording stopped"

    async def cleanup(self, task_id: str, *, keep: bool = False) -> list[str]:
        """Stop any recording for this task and delete its files unless kept."""
        actions: list[str] = []
        try:
            if await self.status() == "running":
                await self.stop()
                actions.append("recording stopped")
        except (OSError, asyncio.TimeoutError):
            actions.append("status check failed")
        for path in self._files.pop(task_id, []):
            if keep:
                destination = Path.home() / "Videos" / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.move(str(path), str(destination))
                    actions.append(f"kept: {destination}")
                except OSError as exc:
                    actions.append(f"keep failed: {exc}")
            else:
                try:
                    path.unlink(missing_ok=True)
                    actions.append(f"deleted: {path.name}")
                except OSError as exc:
                    actions.append(f"delete failed: {exc}")
        directory = temp_dir()
        try:
            directory.rmdir()
            actions.append("temp dir removed")
        except OSError:
            pass
        return actions or ["nothing to clean"]


screen_recorder = ScreenRecorder()
