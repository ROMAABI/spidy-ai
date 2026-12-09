"""Instant command router for common laptop control requests.

Simple imperative commands ("open firefox", "volume up", "how's my RAM")
should not pay a 15-30s reasoning round-trip. These are matched locally and
executed directly; everything else falls through to the LLM agent.
"""

from __future__ import annotations

import asyncio
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus
import shlex

APP_COMMANDS = {
    "firefox": "firefox",
    "zen": "zen-browser",
    "zen browser": "zen-browser",
    "spotify": "spotify",
    "zed": "zed",
    "vscodium": "codium",
    "kitty": "kitty",
    "foot": "foot",
    "mpv": "mpv",
    "settings": "gnome-control-center",
}

ZEN_START_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "start_spidy_zen.sh"

PROCESS_NAMES = {
    "firefox": "firefox",
    "zen": "zen-bin",
    "zen browser": "zen-bin",
    "spotify": "spotify",
    "zed": "zed",
    "vscodium": "codium",
    "kitty": "kitty",
    "foot": "foot",
    "mpv": "mpv",
}

_URL_RE = re.compile(r"https?://[^\s]+", re.I)
_OPEN_RE = re.compile(r"^(?:open|launch|start)\s+(.+)$", re.I)
_YOUTUBE_RE = re.compile(r"^(?:play|watch)\s+(.+?)\s+(?:on|in)\s+youtube$", re.I)
_FULLWIDTH_PLAY_RE = re.compile(
    r"^(?:play|watch)\s+(.+?)"
    r"(?:\s+(?:on|in)\s+(?:youtube|yt))?"
    r"\s+(?:video\s+)?(?:in\s+)?"
    r"(?:full[\s-]*(?:width|screen)|maximi[sz]ed?)\s*$",
    re.I,
)
_FULLSCREEN_ONLY_RE = re.compile(
    r"^(?:(?:can|could)\s+(?:you|u)\s+|please\s+|let's\s+)?"
    r"(?:play\s+(?:it\s+)?)?"
    r"(?:in\s+)?full(?:screen|\s+screen)\s*[.!]?$",
    re.I,
)
_FULLWIDTH_ONLY_RE = re.compile(
    r"^(?:(?:make|put|set|go)\s+(?:it\s+)?(?:in\s+)?)?"
    r"(?:full[\s-]*(?:width|screen)"
    r"|maximi[sz]e(?:\s+(?:the\s+)?(?:video|window|browser))?)$",
    re.I,
)
_CLOSE_RE = re.compile(r"^(?:close|kill|quit)\s+(.+)$", re.I)
_VOLUME_RE = re.compile(r"^(?:(?:volume|sound)\s+)?(up|down|mute|unmute)$", re.I)
_BRIGHT_RE = re.compile(r"^brightness\s+(up|down)$", re.I)
_PLAYER_RE = re.compile(
    r"^(play|pause|playpause|next track|previous track|prev track|now playing|what.s playing)$",
    re.I,
)
_PLAY_SONG_RE = re.compile(r"^play\s+(.+?)(?:\s+song)?$", re.I)
_STAT_RE = re.compile(
    r"^(how.s my |what.s my |show me |get )?(ram|memory|battery|disk|cpu|uptime|ip address|ip)$",
    re.I,
)
_SHOT_RE = re.compile(r"^(take |capture )?screenshot$", re.I)
_LOCK_RE = re.compile(r"^lock( screen)?$", re.I)

# A request that names another platform or browser is handled by the agent,
# which can check the right session; the fast path must never silently redirect
# it to YouTube/Chromium. Word boundaries avoid matching "dozen" or "zenith".
_OTHER_PLATFORMS = (
    "instagram", "insta", "tiktok", "facebook", "reels", "twitter", "x.com",
    "zen", "firefox", "chrome", "chromium", "browser",
    "spotube", "spotify app", "music app",
    "kew", "mpv", "vlc", "cmus", "ncmpcpp", "rhythmbox", "audacious",
    "clementine", "elisa", "amberol", "lollypop", "mplayer", "ffplay",
    "media player", "music player",
)
_OTHER_PLATFORM_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(name) for name in _OTHER_PLATFORMS) + r")\b",
    re.I,
)
_LOCAL_MEDIA_RE = re.compile(
    r"\b(?:local|playlist|play\s*list|folder|dir|directory|library|"
    r"music\s+dir|music\s+folder)\b|(?:~/|/(?:home|tmp|mnt|media)/)",
    re.I,
)
# Words that carry no search intent: "play another video" is not a song title.
_VAGUE_WORDS = frozenset(
    {
        "song", "songs", "video", "videos", "music", "track", "tracks", "tune",
        "it", "this", "that", "them", "these", "those", "one", "another", "some",
        "any", "now", "same", "next", "other", "current", "playing", "please",
        "fullwidth", "full", "width", "screen", "mode",
    }
)
# "play it in fullwidth" means the thing that is already playing.
_CURRENT_ITEM = frozenset(
    {
        "it", "this", "that", "them", "these", "those", "the video", "the song",
        "the music", "current video", "current song", "same video", "same song",
        "current", "video", "song",
    }
)


_CONTEXT_CUES = frozenset(
    {
        "it", "this", "that", "them", "these", "those", "another", "other",
        "same", "again", "now", "current", "previous", "last", "more",
    }
)


def _is_vague(query: str) -> bool:
    """True when the wording has no real search intent of its own."""
    words = re.findall(r"[a-z0-9']+", (query or "").lower())
    if not words:
        return True
    return not any(word not in _VAGUE_WORDS for word in words)


def _has_context_cue(query: str) -> bool:
    """True when the request points back at prior conversation or current state."""
    return any(
        word in _CONTEXT_CUES for word in re.findall(r"[a-z0-9']+", (query or "").lower())
    )


def _means_current_item(query: str) -> bool:
    """True when the phrase refers to what is already playing."""
    cleaned = re.sub(r"[^a-z ]+", " ", (query or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned in _CURRENT_ITEM


def _names_other_platform(text: str) -> bool:
    return bool(
        _OTHER_PLATFORM_RE.search(text or "") or _LOCAL_MEDIA_RE.search(text or "")
    )


@dataclass
class FastCommand:
    shell: str
    label: str
    capture: bool = False
    wait: bool = True
    args: list[str] = field(default_factory=list)
    timeout: float = 20


def _browser_command(script_name: str, arguments: str, label: str) -> FastCommand:
    """Run a media script to completion so the reply reports real playback."""
    script = Path(__file__).resolve().parent.parent / "scripts" / script_name
    return FastCommand(
        shell=f"{sys.executable!r} {str(script)!r} {arguments}".strip(),
        label=label,
        capture=True,
        wait=True,
        timeout=150,
    )


def match_fast_command(text: str) -> FastCommand | None:
    raw = (text or "").strip()
    if not raw:
        return None

    if _FULLSCREEN_ONLY_RE.match(raw):
        return _browser_command("spidy_zen_fullscreen.py", "", "Playing in Zen")

    fullwidth = _FULLWIDTH_PLAY_RE.match(raw)
    if fullwidth:
        query = fullwidth.group(1).strip()
        is_fullscreen = bool(re.search(r"full[\s-]*screen", raw, re.I))
        if _means_current_item(query):
            # "play it in fullwidth" = widen what is already playing.
            flag = "--fullscreen" if is_fullscreen else "--only"
            label = "Fullscreen" if is_fullscreen else "Fullwidth"
            return _browser_command(
                "spidy_chromium_fullwidth.py", flag, f"{label} (current video)"
            )
        if _is_vague(query) or _has_context_cue(query) or _names_other_platform(raw):
            return None  # let the agent ask or act with the right context
        flag = "--fullscreen" if is_fullscreen else ""
        label = "Playing fullscreen" if is_fullscreen else "Playing fullwidth"
        return _browser_command(
            "spidy_chromium_fullwidth.py",
            f"{flag} {shlex.quote(query + ' on youtube')}".strip(),
            f"{label}: {query}",
        )

    if _FULLWIDTH_ONLY_RE.match(raw):
        is_fullscreen = bool(re.search(r"full[\s-]*screen", raw, re.I))
        flag = "--fullscreen" if is_fullscreen else "--only"
        label = "Fullscreen" if is_fullscreen else "Fullwidth"
        return _browser_command(
            "spidy_chromium_fullwidth.py", flag, f"{label} (current video)"
        )

    yt = _YOUTUBE_RE.match(raw)
    if yt:
        query = yt.group(1).strip()
        if _names_other_platform(raw) or _is_vague(query) or _has_context_cue(query):
            return None  # agent handles it with the logged-in session
        return _browser_command(
            "spidy_zen_play.py",
            shlex.quote(query + " on youtube"),
            "Playing in Zen",
        )

    media = re.match(
        r"^(?:play|open|watch)\s+(.+?)\s+(?:on|in)\s+(spotify|soundcloud)$",
        raw,
        re.I,
    )
    if media:
        query = f"{media.group(1)} on {media.group(2)}"
        return _browser_command(
            "spidy_zen_play.py", shlex.quote(query), "Playing in Zen"
        )

    url = _URL_RE.search(raw)
    if url and (_OPEN_RE.match(raw) or raw.startswith("http")):
        return FastCommand(
            shell=f"xdg-open {url.group(0)!r}",
            label=f"Opening {url.group(0)}",
        )

    match = _OPEN_RE.match(raw)
    if match:
        target = match.group(1).strip().lower()
        if target in ("zen", "zen browser"):
            # Explicit "open Zen" requests get the on-demand debug session:
            # the script attaches to an existing ws:6000 server or starts one,
            # with no systemd unit and no auto-restart.
            return FastCommand(
                shell=str(ZEN_START_SCRIPT),
                label=f"Opening {target}",
                capture=True,
                wait=True,
                timeout=45,
            )
        cmd = APP_COMMANDS.get(target)
        if cmd:
            return FastCommand(shell=f"setsid {cmd} >/dev/null 2>&1 &", label=f"Opening {target}", wait=False)
        return None

    match = _CLOSE_RE.match(raw)
    if match:
        target = match.group(1).strip().lower()
        proc = PROCESS_NAMES.get(target)
        if proc:
            return FastCommand(shell=f"pkill -x {proc}", label=f"Closing {target}")
        return None

    match = _VOLUME_RE.match(raw)
    if match:
        action = match.group(1).lower()
        shell = {
            "up": "pactl set-sink-volume @DEFAULT_SINK@ +5%",
            "down": "pactl set-sink-volume @DEFAULT_SINK@ -5%",
            "mute": "pactl set-sink-mute @DEFAULT_SINK@ 1",
            "unmute": "pactl set-sink-mute @DEFAULT_SINK@ 0",
        }[action]
        return FastCommand(shell=shell, label=f"Volume {action}")

    match = _BRIGHT_RE.match(raw)
    if match:
        action = match.group(1).lower()
        return FastCommand(
            shell=f"brightnessctl set {'+10%' if action == 'up' else '10%-'}",
            label=f"Brightness {action}",
        )

    match = _PLAYER_RE.match(raw)
    if match:
        action = match.group(1).lower()
        verbs = {
            "play": "play",
            "pause": "pause",
            "playpause": "play-pause",
            "next track": "next",
            "previous track": "previous",
            "prev track": "previous",
            "now playing": "metadata --format '{{title}} — {{artist}}'",
            "what.s playing": "metadata --format '{{title}} — {{artist}}'",
        }
        verb = verbs[action]
        # Observe the actual MPRIS player first; never fire a bare command blind.
        shell = (
            'P=$(playerctl -l | grep -m1 spotube || true); '
            'if [ -n "$P" ]; then playerctl -p "$P" ' + verb + '; '
            'else playerctl ' + verb + '; fi'
        )
        return FastCommand(
            shell=shell,
            label=action,
            capture=action.startswith("now") or "playing" in action,
        )

    match = _PLAY_SONG_RE.match(raw)
    if match:
        query = match.group(1).strip()
        # A bare "play X" only means YouTube when X names something specific and
        # no other platform was mentioned. "play another video" or
        # "play spiderman edit in instagram" need the agent's context.
        if _names_other_platform(raw) or _is_vague(query) or _has_context_cue(query):
            return None
        return _browser_command(
            "spidy_zen_play.py",
            shlex.quote(query + " on youtube"),
            "Playing in Zen",
        )

    match = _STAT_RE.match(raw)
    if match:
        which = match.group(2).lower()
        shells = {
            "ram": "free -h",
            "memory": "free -h",
            "battery": "upower -i /org/freedesktop/UPower/devices/battery_BAT0 | grep -E 'state|percentage' || true",
            "disk": "df -h /",
            "cpu": "uptime",
            "uptime": "uptime",
            "ip": "hostname -I | awk '{print $1}'",
            "ip address": "hostname -I | awk '{print $1}'",
        }
        return FastCommand(shell=shells[which], label=which, capture=True)

    if _SHOT_RE.match(raw):
        target = Path.home() / "Pictures" / f"spidy-{datetime.now():%Y%m%d-%H%M%S}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        return FastCommand(shell=f"grim {str(target)!r}", label=f"Screenshot saved to {target}")

    if _LOCK_RE.match(raw):
        return FastCommand(shell="loginctl lock-session", label="Screen locked")

    return None


async def run_fast_command(command: FastCommand) -> str:
    proc = await asyncio.create_subprocess_shell(
        command.shell,
        stdout=asyncio.subprocess.PIPE if command.capture else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE if command.capture else asyncio.subprocess.DEVNULL,
    )
    if not command.wait:
        return f"{command.label} (started)"
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=command.timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return f"{command.label} timed out after {command.timeout:g}s"
    detail = out.decode("utf-8", errors="replace").strip() if command.capture else ""
    errors = err.decode("utf-8", errors="replace").strip() if command.capture else ""
    if proc.returncode:
        reason = errors or detail or f"exit code {proc.returncode}"
        return f"{command.label} failed: {reason[:300]}"
    return f"{command.label}{': ' + detail if detail else ''}"


__all__ = ["FastCommand", "match_fast_command", "run_fast_command"]
