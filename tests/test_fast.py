from __future__ import annotations

import pytest

from core.fast import FastCommand, match_fast_command, run_fast_command


@pytest.mark.parametrize(
    "message,label",
    [
        ("open firefox", "Opening firefox"),
        ("launch zen", "Opening zen"),
        ("volume up", "Volume up"),
        ("mute", "Volume mute"),
        ("brightness down", "Brightness down"),
        ("how's my ram", "ram"),
        ("disk", "disk"),
        ("screenshot", "Screenshot saved"),
        ("lock screen", "Screen locked"),
        ("play", "play"),
        ("play asta edit in youtube", "Playing in Chromium: asta edit"),
        ("play dracula fullwidth", "Playing fullwidth: dracula"),
        ("play dracula on youtube fullwidth", "Playing fullwidth: dracula"),
        ("play dracula fullscreen", "Playing fullscreen: dracula"),
        ("fullwidth", "Fullwidth (current video)"),
        ("make it full screen", "Fullscreen (current video)"),
    ],
)
def test_fast_commands_match(message: str, label: str) -> None:
    command = match_fast_command(message)
    assert command is not None
    assert command.label.startswith(label)


def test_media_command_uses_chromium_bridge() -> None:
    command = match_fast_command("play asta edit in youtube")
    assert command is not None
    assert "spidy_chromium_play.py" in command.shell
    assert "mpv" not in command.shell
    assert "xdg-open" not in command.shell
    assert match_fast_command("play lo-fi on spotify") is not None
    assert match_fast_command("play ottam song") is not None


def test_fullwidth_command_uses_fullwidth_script() -> None:
    command = match_fast_command("play dracula fullwidth")
    assert command is not None
    assert "spidy_chromium_fullwidth.py" in command.shell
    assert "dracula" in command.shell
    assert "--fullscreen" not in command.shell

    fullscreen = match_fast_command("play dracula fullscreen")
    assert fullscreen is not None
    assert "--fullscreen" in fullscreen.shell

    only = match_fast_command("make it fullwidth")
    assert only is not None
    assert "--only" in only.shell

    # Plain playback must keep using the original light bridge script.
    assert "spidy_chromium_play.py" in match_fast_command("play ottam song").shell


def test_chromium_scripts_unwrap_mcp_result_envelope() -> None:
    from scripts.spidy_chromium_play import result_value

    raw = '### Result\n"playing"\n### Ran Playwright code\n```js\npaused\n```'
    assert result_value(raw) == "playing"
    assert result_value('### Result\ntrue\n### Page\n') == "true"
    assert result_value("plain") == "plain"


def test_normal_task_falls_through_to_agent() -> None:
    assert match_fast_command("refactor the parser and add tests") is None
    assert match_fast_command("tell me about me") is None


@pytest.mark.asyncio
async def test_fast_command_runs_and_captures_output() -> None:
    result = await run_fast_command(
        FastCommand(shell="printf ok", label="Checked", capture=True)
    )
    assert result == "Checked: ok"
