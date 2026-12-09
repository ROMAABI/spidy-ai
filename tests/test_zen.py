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


@pytest.mark.asyncio
async def test_eval_bidi_retries_without_user_activation(monkeypatch) -> None:
    calls: list[dict] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        calls.append({"method": method, "params": dict(params), "port": port})
        if params.get("userActivation"):
            raise RuntimeError("Zen BiDi script.evaluate failed: userActivation unsupported")
        return {"result": {"value": "ok"}}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    assert await zen.eval_bidi(zen.PLAY_JS, "ctx-1", 6001) == "ok"
    assert calls[0]["params"].get("userActivation") is True
    assert "userActivation" not in calls[1]["params"]


@pytest.mark.asyncio
async def test_zen_session_uses_shared_zen_helpers(monkeypatch) -> None:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "spidy_zen_session",
        Path(__file__).resolve().parent.parent / "scripts" / "spidy_zen_session.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    session = module.ZenSession()
    session.context = "ctx-1"
    seen: list[str] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        expr = str(params.get("expression") or "")
        seen.append(expr)
        if expr == zen.FULLSCREEN_JS:
            return {"result": {"value": "requested"}}
        if expr == zen.FULLSCREEN_CHECK:
            return {"result": {"value": True}}
        return {"result": {"value": "unmuted|playing|1.5|Demo"}}

    monkeypatch.setattr(session.bridge, "call", fake_call)
    assert await session.fullscreen() == "fullscreen"
    assert seen == [zen.FULLSCREEN_JS, zen.FULLSCREEN_CHECK]

    seen.clear()
    assert await session.play("https://www.youtube.com/watch?v=123") == "unmuted|playing|1.5|Demo"
    assert zen.STATUS_JS in seen


@pytest.mark.asyncio
async def test_zen_current_context_skips_about_home_and_tracks_last_navigated(
    monkeypatch, ctx
) -> None:
    zen._LAST_CONTEXT.clear()
    seen_targets: list[str] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        if method == "browsingContext.create":
            return {"context": "ctx-wa"}
        if method == "browsingContext.navigate":
            return {}
        if method == "browsingContext.getTree":
            return {
                "contexts": [
                    {"context": "ctx-wa", "url": "https://web.whatsapp.com/"},
                    {"context": "ctx-home", "url": "about:home"},
                ]
            }
        if method == "script.evaluate":
            seen_targets.append(params["target"]["context"])
            return {"result": {"value": "WhatsApp"}}
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    nav = await zen.zen_navigate(ctx, {"url": "https://web.whatsapp.com"})
    assert nav.ok is True
    ev = await zen.zen_eval(ctx, {"expression": "document.title"})
    assert ev.ok is True
    assert seen_targets == ["ctx-wa"]

    zen._LAST_CONTEXT.clear()
    assert await zen._current_context(zen.DEFAULT_PORT) == "ctx-wa"


def test_bidi_value_decodes_arrays_and_nested_objects() -> None:
    arr_payload = {
        "result": {
            "type": "array",
            "value": [
                {"type": "string", "value": "Mahesh Jack"},
                {"type": "number", "value": 42},
                {"type": "null"},
            ],
        }
    }
    assert zen._bidi_value(arr_payload) == ["Mahesh Jack", 42, None]

    obj_payload = {
        "result": {
            "type": "object",
            "value": [
                ["count", {"type": "number", "value": 2}],
                [
                    "names",
                    {
                        "type": "array",
                        "value": [
                            {"type": "string", "value": "Amma"},
                            {"type": "string", "value": "Mahesh"},
                        ],
                    },
                ],
            ],
        }
    }
    assert zen._bidi_value(obj_payload) == {"count": 2, "names": ["Amma", "Mahesh"]}
