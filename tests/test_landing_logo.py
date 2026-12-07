from __future__ import annotations

from pathlib import Path

import pytest

import sessions.store as store_module
from config.settings import Settings
from tui.app import SpidyTUI
from tui.logo import ASCII_LOGO, TAGLINE, SpidyLogo, build_logo_text


@pytest.fixture()
def app_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("SPIDY_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("SPIDY_MODEL", "test-model")
    monkeypatch.setenv("SPIDY_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(store_module, "data_dir", lambda: tmp_path / "spidy")
    return Settings.load()


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(120, 40), (80, 24), (50, 20)])
async def test_landing_logo_renders_at_three_sizes(
    app_env: Settings, size: tuple[int, int]
) -> None:
    app = SpidyTUI(app_env)
    async with app.run_test(size=size) as pilot:
        await pilot.pause(0.9)
        widget = app.query_one("#landing-brand-title", SpidyLogo)
        rendered = str(widget.render().plain)
        for row in ASCII_LOGO:
            assert row.rstrip() in rendered, f"broken row at {size}: {row!r}"
        assert TAGLINE in rendered
        screenshot = app.export_screenshot()
        assert "<svg" in screenshot


@pytest.mark.asyncio
async def test_narrow_terminal_uses_plain_fallback(app_env: Settings) -> None:
    app = SpidyTUI(app_env)
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.pause(0.9)
        widget = app.query_one("#landing-brand-title", SpidyLogo)
        rendered = str(widget.render().plain)
        assert "SPIDY" in rendered
        assert TAGLINE in rendered
        assert ASCII_LOGO[0].rstrip() not in rendered


def test_logo_colours_and_shimmer_are_per_character() -> None:
    plain = build_logo_text(120)
    shimmer = build_logo_text(120, shimmer_x=0)
    assert plain.plain.startswith(ASCII_LOGO[0])
    assert plain.spans != shimmer.spans
    assert any(span.style and "bold" in str(span.style) for span in plain.spans)
