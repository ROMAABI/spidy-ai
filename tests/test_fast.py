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
        ("play asta edit in youtube", "Playing in Zen"),
        ("play dracula fullwidth", "Playing fullwidth: dracula"),
        ("play dracula on youtube fullwidth", "Playing fullwidth: dracula"),
        ("play dracula fullscreen", "Playing fullscreen: dracula"),
        ("fullwidth", "Fullwidth (current video)"),
        ("make it full screen", "Fullscreen (current video)"),
        ("can u play in fullscreen", "Playing in Zen"),
        ("play in full screen", "Playing in Zen"),
    ],
)
def test_fast_commands_match(message: str, label: str) -> None:
    command = match_fast_command(message)
    assert command is not None
    assert command.label.startswith(label)


@pytest.mark.parametrize(
    "message",
    [
        "play spiderman edit in instagram",
        "play now with other spiderman video",
        "play another video",
        "play it",
        "play this on youtube",
        "play spiderman edits in tiktok",
        "play another video fullwidth",
        "play batman edit in zen youtube",
        "play batman edit in firefox",
        "play something in browser",
        "play any funk u know in spotube",
        "play funk music via spotube",
        "play any phonk song found in music dir play by kew",
        "play song in kew media player",
        "play song in my local play list",
        "play tracks from ~/Music",
    ],
)
def test_contextual_requests_fall_through_to_agent(message: str) -> None:
    """The fast path has no conversation context — never guess what 'it' means."""
    assert match_fast_command(message) is None


def test_open_zen_uses_on_demand_debug_script() -> None:
    command = match_fast_command("open zen")
    assert command is not None
    assert "start_spidy_zen.sh" in command.shell
    assert command.wait is True
    assert command.capture is True


def test_platform_guard_uses_word_boundaries() -> None:
    # "dozen" contains "zen" as a substring but is not a browser name.
    command = match_fast_command("play dozen edits")
    assert command is not None
    assert "spidy_zen_play.py" in command.shell


def test_fullwidth_with_pronoun_widens_current_video() -> None:
    command = match_fast_command("play it in fullwidth")
    assert command is not None
    assert "--only" in command.shell
    assert "spidy_chromium_fullwidth.py" in command.shell


def test_media_command_uses_zen_with_chromium_fallback() -> None:
    command = match_fast_command("play asta edit in youtube")
    assert command is not None
    assert "spidy_zen_play.py" in command.shell
    assert "mpv" not in command.shell
    assert "spidy_chromium_play.py" not in command.shell  # fallback lives inside the wrapper
    assert "xdg-open" not in command.shell
    assert match_fast_command("play lo-fi on spotify") is not None
    assert match_fast_command("play ottam song") is not None


def test_media_commands_wait_for_verified_result() -> None:
    command = match_fast_command("play ottam song in youtube")
    assert command is not None
    assert command.wait is True
    assert command.capture is True
    assert command.timeout >= 60
    assert "setsid" not in command.shell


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
    assert "spidy_zen_play.py" in match_fast_command("play ottam song").shell


def test_chromium_scripts_unwrap_mcp_result_envelope() -> None:
    from scripts.spidy_chromium_play import result_value

    raw = '### Result\n"playing"\n### Ran Playwright code\n```js\npaused\n```'
    assert result_value(raw) == "playing"
    assert result_value('### Result\ntrue\n### Page\n') == "true"
    assert result_value("plain") == "plain"


def test_media_resolution_caches_and_cleans_queries(tmp_path, monkeypatch) -> None:
    from scripts import spidy_chromium_play as play

    monkeypatch.setattr(play, "state_dir", lambda: tmp_path)
    monkeypatch.setattr(
        play, "yt_dlp_lookup", lambda query: "https://youtu.be/" + query.replace(" ", "-")
    )

    url = play.resolve_url("ottam song on youtube")
    assert url == "https://youtu.be/ottam-song"
    assert (tmp_path / "media-urls.json").exists()

    # Second lookup must come from the cache, not from yt-dlp again.
    monkeypatch.setattr(play, "yt_dlp_lookup", lambda query: None)
    assert play.resolve_url("ottam song on youtube") == url


def test_media_resolution_never_blocks_on_a_slow_yt_dlp(monkeypatch) -> None:
    from scripts import spidy_chromium_play as play

    def slow(query: str) -> None:
        raise play.subprocess.TimeoutExpired(cmd="yt-dlp", timeout=25)

    monkeypatch.setattr(play, "yt_dlp_lookup", slow)
    assert play.resolve_url("ottam song on youtube").startswith(
        "https://www.youtube.com/results?search_query="
    )


def test_yt_dlp_skips_live_and_news_results(monkeypatch) -> None:
    from scripts import spidy_chromium_play as play

    class FakeProc:
        returncode = 0
        stdout = (
            "LIVE news coverage\thttps://youtu.be/live\n"
            "Pavazha Malli (Music Video)\thttps://youtu.be/song\n"
        )
        stderr = ""

    monkeypatch.setattr(play.subprocess, "run", lambda *a, **k: FakeProc())
    assert play.yt_dlp_lookup("tamil song") == "https://youtu.be/song"


def test_empty_final_answer_reports_last_tool_result() -> None:
    from core.agent import AgentOrchestrator

    summary = AgentOrchestrator._incomplete_summary([], "Opened video in Zen")
    assert "Opened video in Zen" in summary
    assert "stopped without a final answer" not in summary


def test_normal_task_falls_through_to_agent() -> None:
    assert match_fast_command("refactor the parser and add tests") is None
    assert match_fast_command("tell me about me") is None


@pytest.mark.asyncio
async def test_fast_command_runs_and_captures_output() -> None:
    result = await run_fast_command(
        FastCommand(shell="printf ok", label="Checked", capture=True)
    )
    assert result == "Checked: ok"


@pytest.mark.asyncio
async def test_fast_command_reports_failure_instead_of_claiming_success() -> None:
    result = await run_fast_command(
        FastCommand(shell="echo 'playback did not start' >&2; exit 1", label="Playing", capture=True)
    )
    assert result.startswith("Playing failed:")
    assert "playback did not start" in result


@pytest.mark.asyncio
async def test_fast_command_reports_timeout() -> None:
    result = await run_fast_command(
        FastCommand(shell="sleep 5", label="Playing", capture=True, timeout=0.5)
    )
    assert "timed out" in result
