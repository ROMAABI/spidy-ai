from __future__ import annotations

import subprocess

from core.tts import DEFAULT_BOOST, boost_audio, cache_path, clean_text


def _tone() -> bytes:
    """A quiet 1kHz tone, produced locally (no network needed)."""
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=1000:duration=0.5",
            "-af", "volume=0.1",
            "-f", "mp3", "pipe:1",
        ],
        capture_output=True,
        timeout=60,
        check=True,
    )
    return result.stdout


def _loudness(data: bytes) -> tuple[float, float]:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", "pipe:0", "-af", "volumedetect", "-f", "null", "-"],
        input=data,
        capture_output=True,
        timeout=60,
        check=False,
    )
    text = result.stderr.decode(errors="replace")
    mean = peak = -99.0
    for line in text.splitlines():
        if "mean_volume" in line:
            mean = float(line.split("mean_volume:")[1].split("dB")[0])
        if "max_volume" in line:
            peak = float(line.split("max_volume:")[1].split("dB")[0])
    return mean, peak


def test_boost_audio_raises_level_without_clipping() -> None:
    quiet = _tone()
    loud = boost_audio(quiet, 3.0)
    assert loud

    quiet_mean, _ = _loudness(quiet)
    loud_mean, loud_peak = _loudness(loud)
    assert loud_mean > quiet_mean + 4.0
    assert loud_peak <= 0.1


def test_boost_audio_is_a_noop_below_one() -> None:
    data = _tone()
    assert boost_audio(data, 1.0) == data
    assert boost_audio(data, 0.5) == data


def test_cache_path_includes_boost_level() -> None:
    plain = cache_path("hello", "ta-IN-PallaviNeural", boost=1.0)
    boosted = cache_path("hello", "ta-IN-PallaviNeural", boost=3.0)
    assert plain != boosted


def test_clean_text_strips_markdown() -> None:
    assert clean_text("**Hello** world") == "Hello world"
    assert clean_text("## Heading\n\nbody") == "Heading body"
    assert DEFAULT_BOOST > 1.0
