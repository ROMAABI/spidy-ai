from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.tooling import ToolContext, build_default_registry
from core.tooling import browser as browser_module
from core.tooling import computer
from core.permissions import PermissionManager


@pytest.fixture()
def ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(root=tmp_path)


def test_registry_exposes_computer_and_browser_tools() -> None:
    registry = build_default_registry()
    names = set(registry.names())
    expected = {
        "browser_tabs",
        "browser_navigate",
        "browser_snapshot",
        "browser_click",
        "browser_type",
        "browser_press_key",
        "browser_find",
        "browser_evaluate",
        "browser_screenshot",
        "gui_key",
        "gui_type",
        "gui_mouse",
        "gui_click",
        "gui_screenshot",
        "window_list",
        "window_focus",
        "window_close",
        "process_list",
        "process_signal",
        "system_info",
    }
    assert expected <= names


@pytest.mark.asyncio
async def test_gui_key_sends_raw_keycodes(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        return 0, "", ""

    monkeypatch.setattr(computer, "_run", fake_run)
    result = await computer.gui_key(ctx, {"keys": "28:1 28:0"})

    assert result.ok is True
    assert calls == [["ydotool", "key", "28:1", "28:0"]]


@pytest.mark.asyncio
async def test_gui_key_rejects_shell_metacharacters(ctx: ToolContext) -> None:
    result = await computer.gui_key(ctx, {"keys": "28:1 ; rm -rf /"})
    assert result.ok is False
    assert "keycode" in result.output


@pytest.mark.asyncio
async def test_window_list_parses_hyprctl(ctx: ToolContext, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = [
        {
            "address": "0xabc123",
            "class": "zen",
            "title": "Example",
            "workspace": {"name": "1"},
        }
    ]

    async def fake_run(args: list[str], timeout: int = 30):
        return 0, json.dumps(payload), ""

    monkeypatch.setattr(computer, "_run", fake_run)
    result = await computer.window_list(ctx, {})

    assert result.ok is True
    assert "0xabc123" in result.output
    assert "zen: Example" in result.output


@pytest.mark.asyncio
async def test_window_focus_dispatches_and_verifies(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []
    active = {"address": "0xabc123", "class": "chromium"}

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        if args[1] == "eval":
            return 0, "ok", ""
        return 0, json.dumps(active), ""

    monkeypatch.setattr(computer, "_run", fake_run)
    result = await computer.window_focus(ctx, {"address": "0xabc123"})

    assert result.ok is True
    assert "Focused 0xabc123" in result.output
    expression = calls[0][2]
    assert "hl.dispatch(hl.dsp.focus(" in expression
    assert "hl.dsp.focus(" in expression
    assert calls[1] == ["hyprctl", "-j", "activewindow"]

    active["address"] = "0xdead00"
    active["class"] = "kitty"
    failed = await computer.window_focus(ctx, {"address": "0xabc123"})
    assert failed.ok is False
    assert "active window" in failed.output


def test_browser_bridge_detects_dead_cdp() -> None:
    bridge = browser_module.PlaywrightBridge()
    assert bridge._is_cdp_down("Error: connect ECONNREFUSED 127.0.0.1:9222")
    assert bridge._is_cdp_down("Playwright MCP exited")
    assert not bridge._is_cdp_down("### Result\n- 0: (current) [Home](about:blank)")


@pytest.mark.asyncio
async def test_browser_bridge_restarts_once_after_cdp_loss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = browser_module.PlaywrightBridge()

    class FakeProc:
        returncode = None

    bridge._proc = FakeProc()  # type: ignore[assignment]
    requests: list[dict] = []
    restarts: list[bool] = []

    async def fake_request(method: str, params: dict | None = None) -> dict:
        requests.append({"method": method, "params": params})
        if len(requests) == 1:
            return {
                "content": [
                    {
                        "type": "text",
                        "text": "### Error\nError: connect ECONNREFUSED 127.0.0.1:9222",
                    }
                ]
            }
        return {"content": [{"type": "text", "text": "### Result\n- 0: (current) [OK](about:blank)"}]}

    async def fake_restart() -> None:
        restarts.append(True)

    monkeypatch.setattr(bridge, "_request", fake_request)
    monkeypatch.setattr(bridge, "_restart_after_cdp_loss", fake_restart)

    output = await bridge.call("browser_tabs", {"action": "list"})

    assert "[OK]" in output
    assert restarts == [True]
    assert len(requests) == 2


@pytest.mark.asyncio
async def test_browser_tool_forwards_to_mcp(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_call(tool: str, args: dict | None = None) -> str:
        calls.append((tool, args or {}))
        return "### Result\n- 0: (current) [](about:blank)"

    monkeypatch.setattr(browser_module, "browser_call", fake_call)
    spec = build_default_registry().get("browser_tabs")
    assert spec is not None
    result = await spec.handler(ctx, {"action": "list"})

    assert result.ok is True
    assert "about:blank" in result.output
    assert calls == [("browser_tabs", {"action": "list"})]


def test_browser_and_gui_auto_allowed() -> None:
    manager = PermissionManager(mode="auto")
    assert manager.evaluate("browser", "*").effect == "allow"
    assert manager.evaluate("gui", "*").effect == "allow"

    readonly = PermissionManager(mode="readonly")
    assert readonly.evaluate("browser", "*").effect == "deny"
    assert readonly.evaluate("gui", "*").effect == "deny"


@pytest.mark.asyncio
async def test_zen_tabs_reads_real_rdp_reply(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.tooling import zen

    sent: list[str] = []

    class FakeSocket:
        async def send(self, payload: str) -> None:
            sent.append(payload)

        async def recv(self) -> str:
            return json.dumps(
                {
                    "from": "root",
                    "tabs": [
                        {"title": "Mail", "url": "https://mail.example", "actor": "1"},
                        {"title": "Docs", "url": "https://docs.example", "actor": "2"},
                    ],
                    "selected": 1,
                }
            )

        async def close(self) -> None:
            pass

    async def fake_connect(port: int = 6000):
        return FakeSocket()

    monkeypatch.setattr(zen, "_connect", fake_connect)
    result = await zen.zen_tabs(ctx, {})

    assert result.ok is True
    assert result.metadata["count"] == 2
    assert "Mail — https://mail.example" in result.output
    assert "Docs — https://docs.example" in result.output
    assert json.loads(sent[0]) == {"to": "root", "type": "listTabs"}


@pytest.mark.asyncio
async def test_zen_tabs_reports_missing_server(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.tooling import zen

    async def fake_connect(port: int = 6000):
        raise RuntimeError("Cannot reach Zen's DevTools server")

    monkeypatch.setattr(zen, "_connect", fake_connect)
    result = await zen.zen_tabs(ctx, {})

    assert result.ok is False
    assert "DevTools server" in result.output
