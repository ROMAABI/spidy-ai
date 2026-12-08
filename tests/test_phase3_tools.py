from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import Settings
from core.tooling import ToolContext, build_default_registry
from core.tooling import audio as audio_module
from core.tooling import notify as notify_module
from core.voice import VoiceInput


def ctx(settings: Settings | None = None) -> ToolContext:
    return ToolContext(root=Path("."), settings=settings or Settings())


def test_volume_clamp() -> None:
    assert audio_module._clamp(-5, 100) == 0
    assert audio_module._clamp(150, 100) == 100
    assert audio_module._clamp(40, 100) == 40
    assert audio_module._target("0") == "0"
    assert audio_module._target("bad; rm -rf /") == ""


@pytest.mark.asyncio
async def test_audio_set_volume_on_target(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        return 0, "Volume: 50%", ""

    monkeypatch.setattr(audio_module, "_run", fake_run)
    result = await audio_module.audio(ctx(), {"action": "set_volume", "device": "dummy", "volume": 150})
    assert result.ok is True
    assert calls[0][:3] == ["pactl", "set-sink-volume", "dummy"]
    assert calls[0][3].endswith("%")
    assert int(calls[0][3].rstrip("%")) <= 100


@pytest.mark.asyncio
async def test_audio_requires_confirm_for_default_device(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run(args: list[str], timeout: int = 30):
        return 0, "ok", ""

    monkeypatch.setattr(audio_module, "_run", fake_run)
    denied = await audio_module.audio(ctx(), {"action": "set_default_sink", "device": "dummy"})
    assert denied.ok is False
    assert "confirm" in denied.output
    allowed = await audio_module.audio(ctx(), {"action": "set_default_sink", "device": "dummy", "confirm": True})
    assert allowed.ok is True


@pytest.mark.asyncio
async def test_notify_rate_limit_and_array_args(monkeypatch: pytest.MonkeyPatch) -> None:
    notify_module._recent.clear()
    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout: int = 30):
        calls.append(args)
        return 0, "", ""

    monkeypatch.setattr(notify_module, "_run", fake_run)
    for index in range(5):
        result = await notify_module.notify(ctx(), {"title": f"t{index}", "body": "b", "urgency": "low"})
        assert result.ok is True
    blocked = await notify_module.notify(ctx(), {"title": "sixth"})
    assert blocked.ok is False
    assert "Rate limit" in blocked.output
    assert calls[0][0] == "notify-send"
    assert isinstance(calls[0], list)
    notify_module._recent.clear()


def test_voice_defaults_disabled_and_hotkey_parse() -> None:
    voice = VoiceInput()
    voice.configure(Settings(voice_input_enabled=False))
    assert voice.status()["enabled"] is False
    assert voice.status()["listening"] is False
    voice.configure(Settings(voice_input_enabled=True, voice_input_hotkey="ALT+SHIFT+V"))
    modifiers, key = voice._hotkey()
    assert modifiers == [56, 42]
    assert key == 47
    voice.stop()


def test_zen_play_reply_is_short_and_human() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "spidy_zen_play",
        Path(__file__).resolve().parent.parent / "scripts" / "spidy_zen_play.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    raw = "unmuted|playing|0.2|The Batman | Aane Wala Star | Edit - YouTube"
    assert module.format_status(raw) == "The Batman | Aane Wala Star | Edit - YouTube"


def test_zen_play_wrapper_never_falls_back_to_chromium() -> None:
    source = (Path(__file__).resolve().parent.parent / "scripts" / "spidy_zen_play.py").read_text()
    assert "spidy_zen_session.py" in source
    assert "using Chromium fallback" not in source
    assert "spidy_chromium_play.py" not in source.split("SOCKET =")[0].replace(
        "from spidy_chromium_play import", ""
    )


def test_phase3_tool_permissions() -> None:
    registry = build_default_registry()
    assert registry.get("audio").permission == "gui"
    assert registry.get("notify").permission == "gui"
    assert registry.get("zen_fullscreen").permission == "browser"
