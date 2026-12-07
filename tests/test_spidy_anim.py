from __future__ import annotations

from pathlib import Path

import pytest
from rich.text import Text

import sessions.store as store_module
import spidy_anim as anim
from config.settings import Settings
from tui.app import SpidyTUI
from tui.logo import ASCII_LOGO


@pytest.fixture()
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("SPIDY_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("SPIDY_MODEL", "test-model")
    monkeypatch.setenv("SPIDY_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(store_module, "data_dir", lambda: tmp_path / "spidy")
    return Settings.load()


def test_wordmark_comes_from_single_source() -> None:
    assert anim.LOGO is ASCII_LOGO


def test_working_state_follows_real_events() -> None:
    state = anim.WorkingState()
    assert state.active is False
    state.begin_turn()
    assert state.active is True
    assert state.cur == anim.THINKING

    state.set_phase(anim.TOOL, "bash cat /etc/os-release")
    assert state.cur == anim.TOOL
    assert state.tool_label == "bash cat /etc/os-release"
    state.step()
    assert state.t == 1

    state.end_turn()
    assert state.active is False


@pytest.mark.parametrize(
    "renderer",
    [anim.render_scene, anim.render_logo, anim.render_silk_bar, anim.render_dangling],
)
def test_all_renderers_produce_text_for_every_phase(renderer) -> None:
    state = anim.WorkingState()
    state.begin_turn()
    for phase in range(5):
        state.set_phase(phase)
        state.step()
        rendered = renderer(state)
        assert isinstance(rendered, Text)
        assert rendered.plain.strip()


@pytest.mark.asyncio
async def test_tui_has_silk_bars_and_starts_inactive(app_env: Settings) -> None:
    app = SpidyTUI(app_env)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert app.query_one("#landing-silk-bar") is not None
        assert app.query_one("#chat-silk-bar") is not None
        assert app.working_anim.active is False
