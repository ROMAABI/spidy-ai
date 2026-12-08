from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from config.settings import Settings
from core.mcp import MCPManager
from core.tooling import ToolContext, build_default_registry
from core.tooling import window_manage as wm
from core.tooling import zen_screenshot as zs

MUTATING = {
    "bash", "write", "edit", "patch", "git_commit",
    "gui_key", "gui_type", "gui_mouse", "gui_click", "gui_screenshot",
    "window_focus", "window_close", "window_manage",
    "clipboard_write", "clipboard_read", "zen_open", "zen_navigate",
    "zen_eval", "zen_play", "browser_navigate", "browser_click",
    "browser_type", "browser_press_key", "process_signal",
    "automation_create", "automation_remove", "automation_run", "screen_record",
}


def test_no_mutating_tool_is_registered_as_read() -> None:
    registry = build_default_registry()
    bad = [
        name
        for name in MUTATING
        if registry.get(name) is not None and registry.get(name).permission == "read"
    ]
    assert bad == [], f"Mutating tools registered as read: {bad}"


def test_mcp_config_lists_expected_servers_without_secrets() -> None:
    workspace = Path(__file__).resolve().parent.parent
    manager = MCPManager(workspace, ".spidy/mcp.json")
    names = [config.name for config in manager._load_configs()]
    assert names == ["filesystem", "github", "playwright", "gh_grep", "mongodb"]
    raw = (workspace / ".spidy" / "mcp.json").read_text()
    assert "ghp_" not in raw and "Bearer" not in raw and "token" not in raw.lower()


@pytest.mark.asyncio
async def test_window_manage_blocks_zen_class(tmp_path: Path) -> None:
    from core.tooling.window_manage import window_manage

    context = ToolContext(root=tmp_path, settings=Settings())
    address = "0xabc123"

    async def fake_client(addr: str):
        return {"address": address, "class": "zen", "title": "meeting", "workspace": {"name": "1"}, "at": [0, 0], "size": [100, 100], "fullscreen": 0, "floating": 0}

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(wm, "_client", fake_client)
    try:
        result = await window_manage(context, {"address": address, "action": "maximize"})
        assert result.ok is False
        assert "protected" in result.output.lower()
        assert wm._ALWAYS_BLOCKED <= wm._blocklist(context)
    finally:
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_window_manage_dispatch_targets_exact_address(tmp_path: Path) -> None:
    from core.tooling.window_manage import window_manage

    context = ToolContext(root=tmp_path, settings=Settings(window_manage_blocklist=[]))
    address = "0xdef456"
    calls: list[list[str]] = []

    async def fake_client(addr: str):
        return {"address": address, "class": "kitty", "title": "scratch", "workspace": {"name": "2"}, "at": [10, 20], "size": [800, 600], "fullscreen": 0, "floating": 0}

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        return 0, "ok", ""

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(wm, "_client", fake_client)
    monkeypatch.setattr(wm, "_run", fake_run)
    try:
        result = await window_manage(context, {"address": address, "action": "move", "x": 100, "y": 200})
        assert result.ok is True
        assert calls[0] == ["hyprctl", "dispatch", "movewindow", "100", "200", f"address:{address}"]
        assert result.metadata["state"]["class"] == "kitty"
    finally:
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_zen_screenshot_is_passive(tmp_path: Path) -> None:
    from core.tooling.zen_screenshot import zen_screenshot

    context = ToolContext(root=tmp_path)
    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        if args[:2] == ["hyprctl", "-j"]:
            return 0, json.dumps([{"address": "0xabc", "class": "zen", "at": [100, 50], "size": [900, 700]}]), ""
        return 0, "", ""

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(zs, "_run", fake_run)
    try:
        result = await zen_screenshot(context, {})
        assert result.ok is True
        assert calls[1][0] == "grim"
        assert calls[1][1:3] == ["-g", "100,50 900x700"]
        assert not any("dispatch" in part for call in calls for part in call)
    finally:
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_clipboard_roundtrip_restores_original(tmp_path: Path) -> None:
    from core.tooling.clipboard_read import clipboard_read
    from core.tooling.clipboard_write import clipboard_write

    def paste() -> str:
        proc = subprocess.run(["wl-paste", "--no-newline"], capture_output=True)
        return proc.stdout.decode(errors="replace") if proc.returncode == 0 else ""

    original = paste()
    context = ToolContext(root=tmp_path)
    try:
        written = await clipboard_write(context, {"text": "spidy-test-clipboard"})
        assert written.ok is True
        read = await clipboard_read(context, {"kind": "text"})
        assert read.ok is True
        assert "spidy-test-clipboard" in read.output
    finally:
        await clipboard_write(context, {"text": original})
    assert paste() == original


@pytest.mark.asyncio
async def test_window_manage_maximize_uses_shared_fullscreen_state(tmp_path: Path) -> None:
    from core.tooling.window_manage import window_manage

    context = ToolContext(root=tmp_path, settings=Settings(window_manage_blocklist=[]))
    address = "0xdef456"
    calls: list[list[str]] = []

    async def fake_client(addr: str):
        return {
            "address": address, "class": "kitty", "title": "term",
            "workspace": {"name": "1"}, "at": [0, 0], "size": [1920, 1080],
            "fullscreen": 1, "floating": 0,
        }

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        return 0, "ok", ""

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(wm, "_client", fake_client)
    monkeypatch.setattr(wm, "_run", fake_run)
    try:
        result = await window_manage(context, {"address": address, "action": "maximize"})
        assert result.ok is True
        assert calls[0][:2] == ["hyprctl", "eval"]
        assert "fullscreen_state({internal=1, client=1, window=w})" in calls[0][2]
        assert result.metadata["state"]["fullscreen"] == 1
    finally:
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_hypr_set_fullscreen_state_confirms_active_window() -> None:
    from core.tooling.hypr import set_fullscreen_state

    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout: int = 15):
        calls.append(args)
        if args[:2] == ["hyprctl", "eval"]:
            return 0, "ok", ""
        return 0, json.dumps({"address": "0x1", "class": "chromium", "fullscreen": 2}), ""

    ok, confirmed, win, _err = await set_fullscreen_state(
        2, address=None, wait_seconds=0.0, runner=fake_run
    )
    assert ok is True and confirmed is True
    assert win and win["fullscreen"] == 2
    assert "hl.get_active_window()" in calls[0][2]
    assert calls[1] == ["hyprctl", "-j", "activewindow"]
