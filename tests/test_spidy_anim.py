from __future__ import annotations

import pytest
from rich.text import Text

import spidy_anim as anim


def test_wordmark_is_exact() -> None:
    assert anim.LOGO[0] == "███████╗██████╗ ██╗██████╗ ██╗   ██╗"
    assert all(len(row) == 36 for row in anim.LOGO)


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
