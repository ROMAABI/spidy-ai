"""Push-to-talk voice input, reusing the installed faster-whisper STT stack.

The microphone is open only between key press and key release. Audio bytes stay
in memory and are discarded immediately after transcription; nothing is written
to disk.
"""

from __future__ import annotations

import asyncio
import os
import re
import select
import signal
import struct
from pathlib import Path
from typing import Any, Callable

STT_PYTHON = Path.home() / ".local/share/astra-voice/venv/bin/python3"
STT_CODE = """
import io, sys
from faster_whisper import WhisperModel
data = sys.stdin.buffer.read()
model = WhisperModel("base", device="cpu", compute_type="int8")
segments, _ = model.transcribe(io.BytesIO(data), language=None)
print(" ".join(segment.text for segment in segments).strip())
"""
_KEYCODES = {"ALT": 56, "SHIFT": 42, "CTRL": 29, "SUPER": 125}
_LETTERS = {
    "A": 30, "B": 48, "C": 46, "D": 32, "E": 18, "F": 33, "G": 35, "H": 43,
    "I": 23, "J": 44, "K": 57, "L": 38, "M": 50, "N": 49, "O": 24, "P": 25,
    "Q": 16, "R": 19, "S": 31, "T": 20, "U": 22, "V": 47, "W": 17, "X": 45,
    "Y": 21, "Z": 44,
}


class VoiceInput:
    def __init__(self) -> None:
        self._settings: Any = None
        self._task: asyncio.Task[None] | None = None
        self._recorder: asyncio.subprocess.Process | None = None
        self._listening = False
        self._on_transcript: Callable[[str], None] | None = None
        self._on_state: Callable[[bool], None] | None = None
        self._last_transcript = ""

    @property
    def listening(self) -> bool:
        return self._listening

    def configure(self, settings: Any) -> None:
        self._settings = settings

    def bind(
        self,
        on_transcript: Callable[[str], None] | None = None,
        on_state: Callable[[bool], None] | None = None,
    ) -> None:
        self._on_transcript = on_transcript
        self._on_state = on_state

    def status(self) -> dict[str, Any]:
        enabled = bool(getattr(self._settings, "voice_input_enabled", False)) if self._settings else False
        return {
            "enabled": enabled,
            "listening": self._listening,
            "hotkey": str(getattr(self._settings, "voice_input_hotkey", "ALT+SHIFT+V")) if self._settings else "",
            "last_transcript": self._last_transcript if not self._listening else "",
        }

    def start(self) -> None:
        enabled = bool(getattr(self._settings, "voice_input_enabled", False)) if self._settings else False
        if not enabled or self._task is not None:
            return
        self._task = asyncio.create_task(self._hotkey_loop())
        self._task.add_done_callback(lambda task: setattr(self, "_task", None))

    def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
        if self._recorder is not None and self._recorder.returncode is None:
            try:
                self._recorder.send_signal(signal.SIGINT)
            except (ProcessLookupError, OSError):
                pass
        self._listening = False

    def _hotkey(self) -> tuple[list[int], int]:
        raw = str(getattr(self._settings, "voice_input_hotkey", "ALT+SHIFT+V") or "ALT+SHIFT+V")
        parts = [part.strip().upper() for part in raw.split("+")]
        modifiers = [_KEYCODES[part] for part in parts[:-1] if part in _KEYCODES]
        key = _LETTERS.get(parts[-1], 47)  # default V
        return modifiers, key

    @staticmethod
    def _keyboards() -> list[str]:
        devices: list[str] = []
        try:
            text = Path("/proc/bus/input/devices").read_text()
        except OSError:
            return devices
        for block in text.split("\n\n"):
            if "EV=120013" not in block and "Keyboard" not in block:
                continue
            match = re.search(r"event(\d+)", block)
            if match:
                devices.append(f"/dev/input/event{match.group(1)}")
        return devices

    async def _hotkey_loop(self) -> None:
        modifiers, key = self._hotkey()
        fds: dict[int, Any] = {}
        for path in self._keyboards():
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                fds[fd] = path
            except OSError:
                continue
        if not fds:
            return
        held: set[int] = set()
        try:
            while True:
                ready, _, _ = await asyncio.get_running_loop().run_in_executor(
                    None, lambda: select.select(list(fds), [], [], 0.2)
                )
                for fd in ready:
                    try:
                        data = os.read(fd, 24 * 16)
                    except OSError:
                        continue
                    for offset in range(0, len(data) - 23, 24):
                        _tv_sec, _tv_usec, kind, code, value = struct.unpack("llHHi", data[offset : offset + 24])
                        if kind != 1:  # EV_KEY
                            continue
                        if value == 1:
                            held.add(code)
                        elif value == 0:
                            held.discard(code)
                        if code == key:
                            if value == 1 and all(mod in held for mod in modifiers):
                                await self._start_recording()
                            elif value == 0 and self._listening:
                                await self._finish_recording()
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass

    async def _start_recording(self) -> None:
        if self._listening:
            return
        try:
            self._recorder = await asyncio.create_subprocess_exec(
                "pw-record", "-", "--channels", "1", "--rate", "16000",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            self._listening = True
            if self._on_state:
                self._on_state(True)
        except OSError:
            self._recorder = None

    async def _finish_recording(self) -> None:
        recorder, self._recorder = self._recorder, None
        self._listening = False
        if self._on_state:
            self._on_state(False)
        if recorder is None:
            return
        try:
            recorder.send_signal(signal.SIGINT)
            audio, _ = await asyncio.wait_for(
                recorder.communicate(),
                timeout=int(getattr(self._settings, "voice_input_max_seconds", 15)) if self._settings else 15,
            )
        except (OSError, asyncio.TimeoutError):
            audio = b""
        if not audio or not STT_PYTHON.exists():
            audio = b""  # buffer released
            return
        try:
            proc = await asyncio.create_subprocess_exec(
                str(STT_PYTHON), "-c", STT_CODE,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await asyncio.wait_for(proc.communicate(audio), timeout=120)
            text = out.decode(errors="replace").strip()
        except (OSError, asyncio.TimeoutError):
            text = ""
        audio = b""  # drop the in-memory buffer immediately
        if text:
            self._last_transcript = text
            if self._on_transcript:
                self._on_transcript(text)


voice_input = VoiceInput()
