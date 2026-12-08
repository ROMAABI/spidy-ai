from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from config.settings import Settings
from core.screen.record import ScreenRecorder
from core.screen.watcher import Frame, ScreenWatcher
from core.tooling import ToolContext, ToolRegistry
from core.tooling.types import ToolResult, ToolSpec, object_schema


@pytest.mark.asyncio
async def test_watcher_starts_lazily_and_refcounts_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    watcher = ScreenWatcher()
    watcher.configure(Settings(screen_watcher_enabled=True))

    async def fake_loop(self) -> None:
        while self._tasks:
            await asyncio.sleep(0.05)

    monkeypatch.setattr(ScreenWatcher, "_capture_loop", fake_loop)

    watcher.note_tool_call("read", "t1")
    assert watcher.active is False  # non-screen tool never starts it
    watcher.note_tool_call("gui_key", "t1")
    assert watcher.active is True
    assert set(watcher._tasks) == {"t1"}

    watcher.note_tool_call("browser_tabs", "t2")
    assert set(watcher._tasks) == {"t1", "t2"}
    watcher.release_task("t1")
    assert watcher.active is True  # second task still needs frames
    watcher.release_task("t2")
    assert watcher.active is False
    assert not watcher._frames


@pytest.mark.asyncio
async def test_watcher_disabled_by_config(monkeypatch: pytest.MonkeyPatch) -> None:
    watcher = ScreenWatcher()
    watcher.configure(Settings(screen_watcher_enabled=False))
    watcher.note_tool_call("gui_click", "t1")
    assert watcher.active is False


@pytest.mark.asyncio
async def test_registry_attaches_post_action_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.screen import watcher as watcher_module

    watcher = ScreenWatcher()
    seen: list[str] = []

    def fake_note(tool: str, task_id: str) -> None:
        seen.append(tool)

    async def fake_settle() -> Frame:
        return Frame(captured=1.0, jpeg=b"fake", changed=True)

    monkeypatch.setattr(watcher, "note_tool_call", fake_note)
    monkeypatch.setattr(watcher, "wait_settle", fake_settle)
    monkeypatch.setattr(watcher_module, "screen_watcher", watcher)
    # active requires both a task entry and a live capture task; seed them.
    watcher._tasks["t1"] = 0.0
    watcher._task = asyncio.create_task(asyncio.sleep(10))

    async def handler(_context, _args):
        return ToolResult.success("done")

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="gui_probe",
            description="probe",
            parameters=object_schema({}),
            handler=handler,
            permission="gui",
        )
    )
    context = ToolContext(
        root=Path("."), extras={"task_id": "t1", "vision": True}
    )
    result = await registry.execute("gui_probe", {}, context)

    assert seen == ["gui_probe"]
    assert result.metadata.get("screen_frame", "").startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_recording_cleanup_deletes_task_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    recorder = ScreenRecorder()
    recording = tmp_path / "rec-test.mp4"
    recording.write_bytes(b"fake")
    recorder._files["task-1"] = [recording]

    async def fake_status() -> str:
        return "not running"

    monkeypatch.setattr(recorder, "status", fake_status)
    actions = await recorder.cleanup("task-1")

    assert not recording.exists()
    assert any("deleted" in action for action in actions)
    assert "task-1" not in recorder._files


def test_screen_tool_permissions() -> None:
    from core.tooling import build_default_registry

    registry = build_default_registry()
    assert registry.get("screen_record").permission == "gui"
    assert registry.get("get_screen_state").permission == "gui"
