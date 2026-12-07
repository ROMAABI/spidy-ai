"""Nod-style scheduled automations for Spidy.

An automation is a named list of steps with a cron/interval trigger. Definitions
live in the local config directory; runs are logged to the state directory.
Side-effecting steps are marked so the UI can show that the user pre-approved
them when the automation was created.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from utils.paths import config_dir, state_dir

STEPS_WITH_SIDE_EFFECTS = {"shell", "notify", "tts"}


@dataclass
class Automation:
    name: str
    trigger: dict[str, Any]
    steps: list[dict[str, Any]]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    enabled: bool = True
    approved: bool = False
    last_run: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _directory() -> Path:
    path = config_dir() / "automations"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _log(message: str) -> None:
    try:
        log = state_dir() / "automation.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")
    except OSError:
        pass


def all_automations() -> list[Automation]:
    result: list[Automation] = []
    for path in sorted(_directory().glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            result.append(
                Automation(
                    name=str(data.get("name") or path.stem),
                    trigger=data.get("trigger") or {},
                    steps=data.get("steps") or [],
                    id=str(data.get("id") or path.stem),
                    enabled=bool(data.get("enabled", True)),
                    approved=bool(data.get("approved", False)),
                    last_run=float(data.get("last_run") or 0),
                )
            )
        except (OSError, json.JSONDecodeError, ValueError):
            continue
    return result


def save_automation(item: Automation) -> None:
    (_directory() / f"{item.id}.json").write_text(
        json.dumps(item.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
    )


def remove_automation(automation_id: str) -> bool:
    path = _directory() / f"{automation_id}.json"
    if not path.exists():
        return False
    path.unlink()
    return True


_DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(s|m|h|d)$", re.I)
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def is_due(item: Automation, now: float | None = None) -> bool:
    if not item.enabled or not item.trigger:
        return False
    now = now or time.time()
    trigger = item.trigger
    if trigger.get("cron"):
        return _cron_due(str(trigger["cron"]), item.last_run, now)
    every = trigger.get("every")
    if every:
        match = _DURATION_RE.match(str(every).strip())
        if not match:
            return False
        seconds = float(match.group(1)) * _UNITS[match.group(2).lower()]
        return now - item.last_run >= seconds
    return False


def _cron_due(expression: str, last_run: float, now: float) -> bool:
    parts = expression.split()
    if len(parts) != 5:
        return False
    current = datetime.fromtimestamp(now)
    minute, hour, dom, month, dow = parts
    if not _cron_field(minute, current.minute, 0, 59):
        return False
    if not _cron_field(hour, current.hour, 0, 23):
        return False
    if not _cron_field(month, current.month, 1, 12):
        return False
    if not _cron_field(dom, current.day, 1, 31):
        return False
    if not _cron_field(dow, (current.weekday() + 1) % 7, 0, 6):
        return False
    return datetime.fromtimestamp(last_run).date() < current.date() or now - last_run >= 60


def _cron_field(field: str, value: int, low: int, high: int) -> bool:
    if field == "*":
        return True
    for part in field.split(","):
        if "-" in part:
            start, end = part.split("-", 1)
            try:
                if int(start) <= value <= int(end):
                    return True
            except ValueError:
                continue
        else:
            try:
                if int(part) == value:
                    return True
            except ValueError:
                continue
    return False


async def run_automation(item: Automation) -> list[str]:
    """Execute steps in order and return human-readable results."""
    outputs: list[str] = []
    for step in item.steps:
        kind = str(step.get("kind") or "").lower()
        try:
            if kind == "shell":
                command = str(step.get("command") or "")
                proc = await asyncio.create_subprocess_shell(
                    command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out, err = await asyncio.wait_for(proc.communicate(), timeout=120)
                text = (out or err).decode("utf-8", errors="replace").strip()
                outputs.append(f"shell: {text[:400]}" if text else "shell: done")
            elif kind == "webfetch":
                url = str(step.get("url") or "")
                async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                    response = await client.get(url)
                outputs.append(f"webfetch {url}: HTTP {response.status_code}, {len(response.content)} bytes")
            elif kind == "notify":
                message = str(step.get("message") or item.name)
                proc = await asyncio.create_subprocess_exec(
                    "notify-send", "Spidy", message,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
                outputs.append(f"notify: {message}")
            elif kind == "tts":
                from core.tts import synthesize

                data = synthesize(str(step.get("text") or item.name))
                outputs.append(f"tts: {len(data)} bytes")
            else:
                outputs.append(f"skipped unknown step: {kind}")
        except Exception as exc:  # noqa: BLE001 - one bad step must not kill the run
            outputs.append(f"{kind} failed: {type(exc).__name__}: {exc}")
    item.last_run = time.time()
    save_automation(item)
    _log(f"ran {item.id} ({item.name}): {len(outputs)} steps")
    return outputs


class AutomationScheduler:
    def __init__(self, interval: float = 30.0) -> None:
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="spidy-automations", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            for item in all_automations():
                if is_due(item):
                    asyncio.run(run_automation(item))


_scheduler: AutomationScheduler | None = None


def start_scheduler() -> AutomationScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = AutomationScheduler()
        _scheduler.start()
    return _scheduler


__all__ = [
    "Automation",
    "AutomationScheduler",
    "all_automations",
    "is_due",
    "remove_automation",
    "run_automation",
    "save_automation",
    "start_scheduler",
]
