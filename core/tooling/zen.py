"""Control the user's running Firefox/Zen browser over WebDriver BiDi.

Zen is launched with ``--remote-debugging-port 6001`` and the
``remote.active-protocols = 3`` preference. Unlike Playwright/Chromium, this
client attaches to the user's real, logged-in Zen session and can navigate
tabs and evaluate JavaScript in them.

One BiDi session is kept per process: Firefox allows only one active session,
so creating a new one on every call fails with "Maximum number of active
sessions".
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from core.tooling.media_js import PLAY_JS
from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    integer_prop,
    object_schema,
    string_prop,
)

DEFAULT_PORT = 6001


def _candidate_urls(port: int = DEFAULT_PORT) -> list[str]:
    host = os.getenv("SPIDY_ZEN_DEBUG_HOST", "127.0.0.1")
    return [f"ws://{host}:{port}/session"]


class ZenBridge:
    def __init__(self) -> None:
        self._ws: Any = None
        self._lock = asyncio.Lock()
        self._next_id = 0

    def _url(self, port: int) -> str:
        host = os.getenv("SPIDY_ZEN_DEBUG_HOST", "127.0.0.1")
        return f"ws://{host}:{port}/session"

    async def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._ws is None:
            raise RuntimeError("Zen BiDi session is not connected")
        self._next_id += 1
        request_id = self._next_id
        await self._ws.send(
            json.dumps({"id": request_id, "method": method, "params": params})
        )
        while True:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=30)
            try:
                message = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if message.get("id") != request_id:
                continue
            if message.get("type") == "error" or "error" in message:
                detail = " ".join(
                    str(message.get(key) or "")
                    for key in ("error", "message")
                ).strip()
                raise RuntimeError(f"Zen BiDi {method} failed: {detail}")
            return dict(message.get("result") or {})

    @staticmethod
    def _ensure_zen(port: int) -> None:
        """Launch Zen on demand if its BiDi port is not listening."""
        try:
            import urllib.request

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2):
                return
        except Exception:
            pass
        script = Path(__file__).resolve().parent.parent.parent / "scripts" / "start_spidy_zen.sh"
        try:
            subprocess.run([str(script)], timeout=45, check=False)
        except (OSError, subprocess.SubprocessError):
            pass

    async def _connect(self, port: int) -> None:
        self._ensure_zen(port)
        try:
            import websockets
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise RuntimeError("the 'websockets' package is required for Zen control") from exc
        try:
            self._ws = await websockets.connect(
                self._url(port), open_timeout=8, ping_interval=None, max_size=4_000_000
            )
            try:
                result = await self._rpc(
                    "session.new", {"capabilities": {"alwaysMatch": {}}}
                )
            except RuntimeError as exc:
                # Firefox allows one BiDi session. A previous Spidy process may
                # have left one behind; restart Zen once to reclaim it.
                if "maximum number" not in str(exc).lower():
                    raise
                self._ws = None
                subprocess.run(["pkill", "-x", "zen-bin"], capture_output=True, timeout=15)
                await asyncio.sleep(4)
                self._ensure_zen(port)
                self._ws = await websockets.connect(
                    self._url(port), open_timeout=8, ping_interval=None, max_size=4_000_000
                )
                result = await self._rpc(
                    "session.new", {"capabilities": {"alwaysMatch": {}}}
                )
            if not result.get("sessionId"):
                raise RuntimeError("Zen did not return a BiDi session id")
        except Exception:
            self._ws = None
            raise

    async def call(self, method: str, params: dict[str, Any], port: int) -> dict[str, Any]:
        async with self._lock:
            if self._ws is None:
                await self._connect(port)
            try:
                return await self._rpc(method, params)
            except Exception as exc:
                # A closed socket or stale session can be replaced once by reconnecting.
                msg = str(exc).lower()
                if (
                    "session" not in msg
                    and "closed" not in msg
                    and "connectionclosed" not in type(exc).__name__.lower()
                ):
                    raise
                self._ws = None
                await self._connect(port)
                return await self._rpc(method, params)


_bridge = ZenBridge()


def _port(args: dict[str, Any]) -> int:
    try:
        return int(args.get("port", DEFAULT_PORT))
    except (TypeError, ValueError):
        return DEFAULT_PORT


STATUS_JS = """(() => {
  const v = document.querySelector('video, audio');
  if (!v) return 'no-media';
  return `${v.muted ? 'muted' : 'unmuted'}|${v.paused ? 'paused' : 'playing'}|` +
         `${v.currentTime.toFixed(1)}|${document.title}`;
})()"""


def _decode_remote_value(node: Any) -> Any:
    """Decode a WebDriver BiDi RemoteValue into plain Python data."""
    if not isinstance(node, dict):
        return node
    kind = node.get("type")
    if kind in ("undefined", "null"):
        return None
    val = node.get("value")
    if kind == "array" and isinstance(val, list):
        return [_decode_remote_value(elem) for elem in val]
    if kind == "object" and isinstance(val, list):
        out: dict[str, Any] = {}
        for pair in val:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                k, v = pair
                out[str(_decode_remote_value(k))] = _decode_remote_value(v)
        return out
    if "value" in node:
        return val
    return None


def _bidi_value(result: dict[str, Any]) -> Any:
    if not isinstance(result, dict):
        return result
    inner = result.get("result")
    if isinstance(inner, dict):
        return _decode_remote_value(inner)
    return _decode_remote_value(result)


async def eval_bidi(
    expression: str,
    context: str,
    port: int = DEFAULT_PORT,
    *,
    bridge: ZenBridge | None = None,
    activate: bool = True,
) -> Any:
    """Evaluate a JS expression in a Zen BiDi context, retrying without userActivation if unsupported."""
    active_bridge = bridge if bridge is not None else _bridge
    params: dict[str, Any] = {
        "expression": expression,
        "target": {"context": context},
        "awaitPromise": True,
        "resultOwnership": "none",
    }
    if activate:
        params["userActivation"] = True
    try:
        result = await active_bridge.call("script.evaluate", params, port)
    except RuntimeError as exc:
        if not activate or "useractivation" not in str(exc).lower():
            raise
        params.pop("userActivation", None)
        result = await active_bridge.call("script.evaluate", params, port)
    return _bidi_value(result)


async def _evaluate(expression: str, context: str, port: int) -> Any:
    return await eval_bidi(expression, context, port)


_BLANK_URLS = frozenset({"", "about:blank", "about:home", "about:newtab"})
_LAST_CONTEXT: dict[int, str] = {}


async def _current_context(port: int, selector: str = "") -> str:
    """Resolve a live Zen tab: explicit selector > last active > media tab > real tab."""
    tree = await _bridge.call("browsingContext.getTree", {}, port)
    contexts = tree.get("contexts") or []
    live = {str(c.get("context") or ""): c for c in contexts}

    sel = (selector or "").strip()
    if sel:
        if sel in live:
            _LAST_CONTEXT[port] = sel
            return sel
        tabs = [c for c in contexts if str(c.get("url") or "") not in ("", "about:blank")]
        if sel.isdigit() and 0 <= int(sel) < len(tabs):
            chosen = str(tabs[int(sel)].get("context") or "")
            if chosen:
                _LAST_CONTEXT[port] = chosen
                return chosen
        low = sel.lower()
        for c in tabs:
            if low in str(c.get("url") or "").lower():
                chosen = str(c.get("context") or "")
                if chosen:
                    _LAST_CONTEXT[port] = chosen
                    return chosen

    remembered = _LAST_CONTEXT.get(port, "")
    if remembered and remembered in live:
        return remembered

    media = [
        context
        for context in contexts
        if "youtube.com/watch" in str(context.get("url") or "")
        or "video" in str(context.get("url") or "")
    ]
    if media:
        return str(media[-1].get("context") or "")
    real = [
        context
        for context in contexts
        if str(context.get("url") or "") not in _BLANK_URLS
    ]
    if real:
        return str(real[-1].get("context") or "")
    if contexts:
        return str(contexts[-1].get("context") or "")
    created = await _bridge.call("browsingContext.create", {"type": "tab"}, port)
    return str(created.get("context") or "")


async def list_tabs(port: int = DEFAULT_PORT) -> list[dict[str, Any]]:
    result = await _bridge.call("browsingContext.getTree", {}, port)
    tabs: list[dict[str, Any]] = []
    for context in result.get("contexts", []):
        url = str(context.get("url") or "")
        if not url or url == "about:blank":
            continue
        tabs.append(
            {
                "title": url.rsplit("/", 1)[-1][:80] or url,
                "url": url,
                "actor": str(context.get("context") or ""),
            }
        )
    return tabs


async def zen_open(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Ensure Zen is running with the BiDi debugging port available."""
    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "start_spidy_zen.sh"
    try:
        proc = await asyncio.create_subprocess_exec(
            str(script),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=50)
    except (OSError, asyncio.TimeoutError) as exc:  # noqa: BLE001
        return ToolResult.failure(f"Zen launch failed: {exc}")
    text = (out or err).decode("utf-8", errors="replace").strip()
    if proc.returncode:
        return ToolResult.failure(text or "Zen launch failed")
    return ToolResult.success(text or "Zen debug session ready.")


async def zen_tabs(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        tabs = await list_tabs(_port(args))
    except Exception as exc:  # noqa: BLE001 - tool boundary
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    lines = [f"{index}: {tab['title']} — {tab['url']}" for index, tab in enumerate(tabs)]
    return ToolResult.success(
        "\n".join(lines) if lines else "No pages open in Zen.",
        count=len(tabs),
        tabs=tabs,
    )


async def zen_navigate(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return ToolResult.failure("url must be an http(s) URL")
    try:
        port = _port(args)
        created = await _bridge.call("browsingContext.create", {"type": "tab"}, port)
        context = str(created.get("context") or await _current_context(port))
        result = await _bridge.call(
            "browsingContext.navigate",
            {"context": context, "url": url, "wait": "none"},
            port,
        )
        if context:
            _LAST_CONTEXT[port] = context
    except Exception as exc:  # noqa: BLE001
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    return ToolResult.success(
        f"Opened {url} in Zen (context={context})",
        requested_url=url,
        context=context,
        bidi=result,
    )


async def zen_eval(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    expression = str(args.get("expression") or "").strip()
    if not expression:
        return ToolResult.failure("expression is required")
    selector = str(args.get("context") or "").strip()
    try:
        port = _port(args)
        target = await _current_context(port, selector)
        value = await _evaluate(expression, target, port)
    except Exception as exc:  # noqa: BLE001
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    if value is None:
        return ToolResult.success("")
    if isinstance(value, (dict, list)):
        return ToolResult.success(json.dumps(value, ensure_ascii=False)[:4000])
    return ToolResult.success(str(value)[:4000])


FULLSCREEN_JS = """(() => {
  const v = document.querySelector('video, audio');
  if (!v) return 'no-video';
  if (document.fullscreenElement) return 'already';
  v.requestFullscreen({ navigationUI: 'hide' }).catch(() => {});
  return 'requested';
})()"""
FULLSCREEN_CHECK = "() => Boolean(document.fullscreenElement)"


async def fullscreen_context(
    context: str, port: int = DEFAULT_PORT, *, bridge: ZenBridge | None = None
) -> str:
    """Request fullscreen on the tab's media element and confirm within 5s."""
    result = await eval_bidi(FULLSCREEN_JS, context, port, bridge=bridge, activate=True)
    if result in ("no-video", None):
        return "no-video"
    for _ in range(10):
        if await eval_bidi(FULLSCREEN_CHECK, context, port, bridge=bridge, activate=False) is True:
            return "fullscreen"
        await asyncio.sleep(0.5)
    return "not-confirmed"


async def play_context(
    context: str, port: int = DEFAULT_PORT, *, bridge: ZenBridge | None = None
) -> str:
    """Poll media state in a tab, unmuting/playing until active playback starts."""
    status = "no-media"
    for _ in range(20):
        status = str(await eval_bidi(STATUS_JS, context, port, bridge=bridge, activate=False) or "")
        if "unmuted|playing|" in status and not status.startswith("unmuted|playing|0.0|"):
            break
        await eval_bidi(PLAY_JS, context, port, bridge=bridge, activate=True)
        await asyncio.sleep(1)
    return status


async def zen_fullscreen(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    """Put the current Zen media tab into fullscreen and verify it."""
    try:
        port = _port(args)
        target = await _current_context(port)
        outcome = await fullscreen_context(target, port)
    except Exception as exc:  # noqa: BLE001
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    if outcome == "no-video":
        return ToolResult.failure("No video in the current Zen tab")
    if outcome == "fullscreen":
        return ToolResult.success("Playing in Zen: fullscreen")
    return ToolResult.failure("Zen fullscreen was requested but not confirmed")


async def zen_play(context: ToolContext, args: dict[str, Any]) -> ToolResult:
    url = str(args.get("url") or "").strip()
    if url and not url.startswith(("http://", "https://")):
        return ToolResult.failure("url must be an http(s) URL")
    try:
        port = _port(args)
        if url:
            created = await _bridge.call("browsingContext.create", {"type": "tab"}, port)
            context = str(created.get("context") or await _current_context(port))
            await _bridge.call(
                "browsingContext.navigate",
                {"context": context, "url": url, "wait": "none"},
                port,
            )
        else:
            context = await _current_context(port)
        status = await play_context(context, port)
    except Exception as exc:  # noqa: BLE001
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    if "unmuted|playing" not in status:
        return ToolResult.failure(f"Zen playback not verified: {status}")
    return ToolResult.success(f"Playing in Zen: {status}", status=status, url=url)


def zen_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name="zen_open",
            description="Ensure Zen is running with WebDriver BiDi on port 6001.",
            parameters=object_schema({}),
            handler=zen_open,
            permission="gui",
        ),
        ToolSpec(
            name="zen_tabs",
            description=(
                "List the REAL tabs of the user's running Firefox/Zen session over "
                "WebDriver BiDi (port 6001). Use when the user says 'in Zen' or asks "
                "about their open tabs. This is the user's logged-in browser."
            ),
            parameters=object_schema({"port": integer_prop("BiDi port (default 6001)")}),
            handler=zen_tabs,
        ),
        ToolSpec(
            name="zen_navigate",
            description="Open a URL in a new tab of the user's Zen browser.",
            parameters=object_schema(
                {"url": string_prop("http(s) URL"), "port": integer_prop("BiDi port")}
            ),
            handler=zen_navigate,
            permission="browser",
        ),
        ToolSpec(
            name="zen_eval",
            description="Evaluate JavaScript in a Zen tab (defaults to last navigated/active real tab; batch DOM queries in one script).",
            parameters=object_schema(
                {
                    "expression": string_prop("JavaScript expression"),
                    "context": string_prop("Optional tab index ('0'), URL substring, or BiDi context ID"),
                    "port": integer_prop("BiDi port"),
                }
            ),
            handler=zen_eval,
            permission="browser",
        ),
        ToolSpec(
            name="zen_fullscreen",
            description="Put the current Zen video into fullscreen and verify it.",
            parameters=object_schema({"port": integer_prop("BiDi port")}),
            handler=zen_fullscreen,
            permission="browser",
        ),
        ToolSpec(
            name="zen_play",
            description=(
                "Play a URL in Zen and unmute the video. Use for 'play X in Zen' — "
                "never substitute Chromium when the user named Zen."
            ),
            parameters=object_schema(
                {
                    "url": string_prop("Optional video URL; omit to unmute the current tab"),
                    "port": integer_prop("BiDi port"),
                }
            ),
            handler=zen_play,
            permission="browser",
        ),
    ]


__all__ = [
    "DEFAULT_PORT",
    "FULLSCREEN_CHECK",
    "FULLSCREEN_JS",
    "PLAY_JS",
    "STATUS_JS",
    "ZenBridge",
    "eval_bidi",
    "fullscreen_context",
    "list_tabs",
    "play_context",
    "zen_tools",
]
