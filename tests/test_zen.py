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


@pytest.mark.asyncio
async def test_zen_trusted_type_press_key_and_click(monkeypatch, ctx) -> None:
    zen._LAST_CONTEXT.clear()
    calls: list[tuple[str, dict]] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        calls.append((method, params))
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "ctx-wa", "url": "https://web.whatsapp.com/"}]}
        if method == "script.evaluate":
            expr = str(params.get("expression") or "")
            if "getBoundingClientRect" in expr:
                return {
                    "result": {
                        "type": "object",
                        "value": [
                            ["x", {"type": "number", "value": 120}],
                            ["y", {"type": "number", "value": 240}],
                            ["tag", {"type": "string", "value": "DIV"}],
                            ["text", {"type": "string", "value": "Barath"}],
                        ],
                    }
                }
            return {"result": {"type": "string", "value": "ok"}}
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)

    res_type = await zen.zen_type(
        ctx, {"text": "hi", "selector": "div[contenteditable='true']", "submit": True}
    )
    assert res_type.ok is True
    key_calls = [p for m, p in calls if m == "input.performActions"]
    assert len(key_calls) == 1
    seq = key_calls[0]["actions"][0]["actions"]
    assert seq[0] == {"type": "keyDown", "value": "h"}
    assert seq[-2] == {"type": "keyDown", "value": "\uE007"}  # Return/Enter submit

    calls.clear()
    res_key = await zen.zen_press_key(ctx, {"key": "Ctrl+a"})
    assert res_key.ok is True
    chord = calls[-1][1]["actions"][0]["actions"]
    assert chord[0] == {"type": "keyDown", "value": "\uE009"}
    assert chord[1] == {"type": "keyDown", "value": "a"}

    calls.clear()
    res_click = await zen.zen_click(ctx, {"text": "Barath"})
    assert res_click.ok is True
    mouse = [p for m, p in calls if m == "input.performActions"][0]["actions"][0]
    assert mouse["type"] == "pointer"
    assert mouse["actions"][0]["x"] == 120 and mouse["actions"][0]["y"] == 240
    eval_expr = [p for m, p in calls if m == "script.evaluate"][0]["expression"]
    assert "span[title]" in eval_expr
    assert "tier < best.tier" in eval_expr
    assert "area < best.area" in eval_expr


@pytest.mark.asyncio
async def test_zen_click_prefers_exact_smallest_match_over_sidebar_wrapper(
    ctx: ToolContext, monkeypatch
) -> None:
    import json
    import shutil
    import subprocess

    captured: list[str] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "tab-1", "url": "https://web.whatsapp.com"}]}
        if method == "script.evaluate":
            captured.append(params["expression"])
            return {
                "result": {
                    "type": "object",
                    "value": [
                        ["x", {"type": "number", "value": 180}],
                        ["y", {"type": "number", "value": 460}],
                        ["tag", {"type": "string", "value": "SPAN"}],
                        ["text", {"type": "string", "value": "Barath"}],
                    ],
                }
            }
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    res = await zen.zen_click(ctx, {"text": "Barath "})
    assert res.ok is True
    assert len(captured) == 1
    expr = captured[0]

    js_runtime = shutil.which("bun") or shutil.which("node")
    if js_runtime:
        harness = f"""
        const nodes = [
          {{
            tagName: 'DIV',
            innerText: 'Chats\\nBarathi sir\\nBarath\\n15/11/2026',
            getAttribute: () => null,
            getBoundingClientRect: () => ({{ left: 100, top: 100, width: 490, height: 580 }}),
            scrollIntoView: () => {{}},
          }},
          {{
            tagName: 'SPAN',
            innerText: 'Barathi sir',
            getAttribute: k => k === 'title' ? 'Barathi sir' : null,
            getBoundingClientRect: () => ({{ left: 140, top: 380, width: 120, height: 20 }}),
            scrollIntoView: () => {{}},
          }},
          {{
            tagName: 'SPAN',
            innerText: 'Barath',
            getAttribute: k => k === 'title' ? 'Barath' : null,
            getBoundingClientRect: () => ({{ left: 140, top: 450, width: 80, height: 20 }}),
            scrollIntoView: () => {{}},
          }},
        ];
        globalThis.document = {{
          querySelector: () => null,
          querySelectorAll: () => nodes,
        }};
        console.log(JSON.stringify({expr}));
        """
        out = subprocess.check_output([js_runtime, "-e", harness], text=True).strip()
        picked = json.loads(out)
        assert picked["tag"] == "SPAN"
        assert picked["text"] == "Barath"
        assert picked["x"] == 180 and picked["y"] == 460


@pytest.mark.asyncio
async def test_zen_session_recovers_from_stale_closed_tab(monkeypatch) -> None:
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
    session.context = "dead-tab-id"
    calls: list[tuple[str, dict]] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        calls.append((method, params))
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "other-tab", "url": "https://example.com"}]}
        if method == "browsingContext.create":
            return {"context": "fresh-tab-id"}
        if method == "browsingContext.navigate":
            if params["context"] == "dead-tab-id":
                raise RuntimeError("Zen BiDi browsingContext.navigate failed: no such frame Browsing Context with id dead-tab-id not found")
            assert params["context"] == "fresh-tab-id"
            return {}
        return {"result": {"value": "unmuted|playing|0.2|Fresh Video"}}

    monkeypatch.setattr(session.bridge, "call", fake_call)
    status = await session.play("https://www.youtube.com/watch?v=fresh")
    assert status == "unmuted|playing|0.2|Fresh Video"
    assert session.context == "fresh-tab-id"
    assert any(m == "browsingContext.create" for m, _ in calls)


@pytest.mark.asyncio
async def test_zen_click_handles_playwright_text_prefix(ctx: ToolContext, monkeypatch) -> None:
    captured: list[str] = []

    async def fake_call(method: str, params: dict, port: int) -> dict:
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "tab-1", "url": "https://web.whatsapp.com"}]}
        if method == "script.evaluate":
            captured.append(params["expression"])
            return {
                "result": {
                    "type": "object",
                    "value": [
                        ["x", {"type": "number", "value": 200}],
                        ["y", {"type": "number", "value": 300}],
                        ["tag", {"type": "string", "value": "SPAN"}],
                        ["text", {"type": "string", "value": "Mahesh Jack"}],
                    ],
                }
            }
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    res = await zen.zen_click(ctx, {"selector": "text=Mahesh Jack"})
    assert res.ok is True
    assert 'const sel = ""' in captured[0]
    assert 'const txt = "mahesh jack"' in captured[0]


@pytest.mark.asyncio
async def test_zen_send_message_one_call_flow(ctx: ToolContext, monkeypatch) -> None:
    actions_sent: list[dict] = []
    header_checks = 0

    async def fake_call(method: str, params: dict, port: int) -> dict:
        nonlocal header_checks
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "wa-tab", "url": "https://web.whatsapp.com/"}]}
        if method == "script.evaluate":
            expr = str(params.get("expression") or "")
            if "seen.length" in expr:
                header_checks += 1
                if header_checks == 1:
                    return {"result": {"type": "null"}}
                return {
                    "result": {
                        "type": "object",
                        "value": [
                            ["matched", {"type": "boolean", "value": True}],
                            ["header", {"type": "string", "value": "Barath"}],
                        ],
                    }
                }
            if "conversation-compose-box-input" in expr:
                return {
                    "result": {
                        "type": "object",
                        "value": [
                            ["x", {"type": "number", "value": 600}],
                            ["y", {"type": "number", "value": 700}],
                        ],
                    }
                }
            return {
                "result": {
                    "type": "object",
                    "value": [
                        ["x", {"type": "number", "value": 250}],
                        ["y", {"type": "number", "value": 90}],
                    ],
                }
            }
        if method == "input.performActions":
            actions_sent.append(params["actions"][0])
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    res = await zen.zen_send_message(
        ctx,
        {"url": "https://web.whatsapp.com", "contact": "Barath", "message": "hi"},
    )
    assert res.ok is True
    assert "Barath" in res.output
    key_batches = [a["actions"] for a in actions_sent if a["type"] == "key"]
    assert len(key_batches) == 2
    assert key_batches[-1][-2]["value"] == "\uE007"  # Enter submit


@pytest.mark.asyncio
async def test_zen_send_message_aborts_on_wrong_header(ctx: ToolContext, monkeypatch) -> None:
    actions_sent: list[dict] = []
    header_checks = 0

    async def fake_call(method: str, params: dict, port: int) -> dict:
        nonlocal header_checks
        if method == "browsingContext.getTree":
            return {"contexts": [{"context": "wa-tab", "url": "https://web.whatsapp.com/"}]}
        if method == "script.evaluate":
            expr = str(params.get("expression") or "")
            if "seen.length" in expr:
                header_checks += 1
                if header_checks == 1:
                    return {"result": {"type": "null"}}
                return {
                    "result": {
                        "type": "object",
                        "value": [
                            ["matched", {"type": "boolean", "value": False}],
                            ["header", {"type": "string", "value": "Barathi Sir"}],
                        ],
                    }
                }
            return {
                "result": {
                    "type": "object",
                    "value": [
                        ["x", {"type": "number", "value": 250}],
                        ["y", {"type": "number", "value": 90}],
                    ],
                }
            }
        if method == "input.performActions":
            actions_sent.append(params["actions"][0])
        return {}

    monkeypatch.setattr(zen._bridge, "call", fake_call)
    res = await zen.zen_send_message(
        ctx,
        {"url": "https://web.whatsapp.com", "contact": "Barath", "message": "hi"},
    )
    assert res.ok is False
    assert "Barathi Sir" in res.output
    key_batches = [a["actions"] for a in actions_sent if a["type"] == "key"]
    assert len(key_batches) == 1  # only typed search query, never sent message!
