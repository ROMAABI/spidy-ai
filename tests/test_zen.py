from __future__ import annotations

import pytest

from core.tooling import zen
from core.tooling.types import ToolContext


@pytest.fixture
def ctx(tmp_path) -> ToolContext:
    return ToolContext(root=tmp_path)


def test_bidi_websocket_path_is_first_candidate() -> None:
    assert zen._candidate_urls(6001)[0] == "ws://127.0.0.1:6001/session"


def test_tool_registry_exposes_on_demand_open() -> None:
    names = {tool.name for tool in zen.zen_tools()}
    assert {"zen_open", "zen_tabs", "zen_navigate", "zen_eval", "zen_play"} <= names


@pytest.mark.asyncio
async def test_zen_open_attaches_to_existing_session(monkeypatch, ctx) -> None:
    class FakeProc:
        returncode = 0

        async def communicate(self):
            return b"Attached to the existing Zen debug session.\n", b""

    async def fake_exec(*args, **kwargs):
        assert str(args[0]).endswith("start_spidy_zen.sh")
        return FakeProc()

    monkeypatch.setattr(zen.asyncio, "create_subprocess_exec", fake_exec)
    result = await zen.zen_open(ctx, {})
    assert result.ok is True
    assert "Attached" in result.output


@pytest.mark.asyncio
async def test_zen_open_reports_launch_failure(monkeypatch, ctx) -> None:
    class FakeProc:
        returncode = 1

        async def communicate(self):
            return b"", b"Port 6000 is occupied by a server that is not Zen WebSocket debugging.\n"

    async def fake_exec(*args, **kwargs):
        return FakeProc()

    monkeypatch.setattr(zen.asyncio, "create_subprocess_exec", fake_exec)
    result = await zen.zen_open(ctx, {})
    assert result.ok is False
    assert "occupied" in result.output
