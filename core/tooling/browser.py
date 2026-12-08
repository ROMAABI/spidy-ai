"""Browser tools backed by a persistent Playwright MCP stdio session.

Spidy does not reimplement browser automation: it drives the same Playwright
MCP server the environment already uses. The bridge starts it once per process,
performs the MCP handshake, and keeps request/response IDs matched while the
agent works across multiple turns and tabs.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

from core.tooling.types import (
    ToolContext,
    ToolResult,
    ToolSpec,
    boolean_prop,
    integer_prop,
    object_schema,
    string_prop,
)

DEFAULT_COMMAND = (
    "npx -y @playwright/mcp --cdp-endpoint http://127.0.0.1:9222"
)
CALL_TIMEOUT = 90

_ALLOWED_TOOLS = frozenset(
    {
        "browser_tabs",
        "browser_navigate",
        "browser_navigate_back",
        "browser_snapshot",
        "browser_click",
        "browser_type",
        "browser_press_key",
        "browser_find",
        "browser_evaluate",
        "browser_take_screenshot",
        "browser_hover",
        "browser_drag",
        "browser_resize",
        "browser_wait_for",
        "browser_close",
    }
)


class PlaywrightBridge:
    """Async JSON-RPC client for a long-lived Playwright MCP subprocess."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._reader: asyncio.Task[None] | None = None
        self._stderr_reader: asyncio.Task[None] | None = None
        self._stderr_tail = ""

    def _command(self) -> list[str]:
        raw = os.getenv("SPIDY_BROWSER_MCP_COMMAND", DEFAULT_COMMAND).strip()
        return shlex.split(raw)

    @staticmethod
    def _is_cdp_down(message: str) -> bool:
        lowered = (message or "").lower()
        if "playwright mcp exited" in lowered:
            return True
        return "econnrefused" in lowered or (
            "127.0.0.1:9222" in lowered and "connect" in lowered
        )

    @staticmethod
    def _result_text(result: dict[str, Any]) -> str:
        return "\n".join(
            str(item.get("text") or "")
            for item in (result.get("content") or [])
            if isinstance(item, dict) and item.get("type") == "text"
        )

    async def _restart_after_cdp_loss(self) -> None:
        """Drop the stale MCP session, relaunch Chromium on demand, retry once."""
        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except Exception:  # noqa: BLE001 - best effort teardown
                pass
        self._proc = None
        self._ensure_cdp()
        await self._start()

    @staticmethod
    def _ensure_cdp() -> None:
        """Start the dedicated Chromium if its CDP endpoint is not up."""
        try:
            with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=2):
                return
        except Exception:
            pass
        script = Path(__file__).resolve().parent.parent.parent / "scripts" / "start_spidy_chromium.sh"
        subprocess.run([str(script)], timeout=30, check=False)
        for _ in range(10):
            try:
                with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1):
                    return
            except Exception:
                time.sleep(0.5)
        raise RuntimeError(
            "Chromium CDP did not come up on 127.0.0.1:9222. If Chromium is already "
            "open with this profile, close it completely (it cannot attach to a "
            "running browser) and run the command again."
        )

    async def _start(self) -> None:
        self._ensure_cdp()
        proc = await asyncio.create_subprocess_exec(
            *self._command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._proc = proc
        self._reader = asyncio.create_task(self._read_stdout(proc))
        self._stderr_reader = asyncio.create_task(self._read_stderr(proc))
        await self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "spidy", "version": "0.1.0"},
            },
        )
        await self._notify("notifications/initialized", {})

    async def _read_stdout(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            try:
                message = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            request_id = message.get("id")
            future = self._pending.pop(request_id, None) if isinstance(request_id, int) else None
            if future is not None and not future.done():
                future.set_result(message)
        for future in self._pending.values():
            if not future.done():
                future.set_result({"error": {"message": "Playwright MCP exited"}})
        self._pending.clear()

    async def _read_stderr(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        lines: list[str] = []
        while True:
            line = await proc.stderr.readline()
            if not line:
                break
            lines.append(line.decode("utf-8", errors="replace").strip())
        self._stderr_tail = "\n".join(lines[-20:])

    async def _send(self, payload: dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write((json.dumps(payload) + "\n").encode())
        await self._proc.stdin.drain()

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert self._proc is not None
        self._next_id += 1
        request_id = self._next_id
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[request_id] = future
        await self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        try:
            message = await asyncio.wait_for(future, timeout=CALL_TIMEOUT)
        except asyncio.TimeoutError:
            self._pending.pop(request_id, None)
            raise RuntimeError(
                f"Playwright MCP timed out after {CALL_TIMEOUT}s"
                + (f": {self._stderr_tail}" if self._stderr_tail else "")
            )
        if "error" in message:
            detail = message["error"].get("message", message["error"])
            raise RuntimeError(f"Playwright MCP: {detail}")
        return dict(message.get("result") or {})

    async def call(self, tool: str, args: dict[str, Any] | None = None) -> str:
        if tool not in _ALLOWED_TOOLS:
            raise ValueError(
                f"Unknown browser tool '{tool}'. Allowed: {', '.join(sorted(_ALLOWED_TOOLS))}"
            )
        async with self._lock:
            if self._proc is None or self._proc.returncode is not None:
                await self._start()
            try:
                result = await self._request(
                    "tools/call", {"name": tool, "arguments": args or {}}
                )
                # MCP reports tool errors as normal results with isError set, so
                # inspect the text too — not just raised exceptions.
                if self._is_cdp_down(self._result_text(result)):
                    raise RuntimeError(self._result_text(result))
            except RuntimeError as exc:
                # The MCP server can outlive Chromium. Recover once by relaunching
                # the browser on demand instead of retrying the same dead session.
                if not self._is_cdp_down(str(exc)):
                    raise
                await self._restart_after_cdp_loss()
                result = await self._request(
                    "tools/call", {"name": tool, "arguments": args or {}}
                )
        parts: list[str] = []
        for item in result.get("content") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and item.get("text"):
                parts.append(str(item["text"]))
            elif item.get("type") == "image":
                parts.append(f"[image saved: {item.get('path') or 'inline artifact'}]")
        return "\n".join(parts) or json.dumps(result, ensure_ascii=False)[:4000]


_bridge: PlaywrightBridge | None = None


def bridge() -> PlaywrightBridge:
    global _bridge
    if _bridge is None:
        _bridge = PlaywrightBridge()
    return _bridge


async def browser_call(tool: str, args: dict[str, Any] | None = None) -> str:
    return await bridge().call(tool, args)


def forward_handler(name: str) -> Any:
    """Build an async tool handler that forwards arguments to Playwright MCP."""

    async def handler(_context: ToolContext, args: dict[str, Any]) -> ToolResult:
        try:
            output = await browser_call(name, args)
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolResult.failure(f"{type(exc).__name__}: {exc}")
        return ToolResult.success(output)

    return handler


async def browser_screenshot_tool(
    context: ToolContext, args: dict[str, Any]
) -> ToolResult:
    raw = str(args.get("filename") or "screenshots/browser.png")
    try:
        path = context.resolve(raw)
    except ValueError as exc:
        return ToolResult.failure(str(exc))
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "filename": str(path),
        "fullPage": bool(args.get("full_page", False)),
        "scale": str(args.get("scale", "css")),
    }
    try:
        output = await browser_call("browser_take_screenshot", payload)
    except Exception as exc:  # noqa: BLE001
        return ToolResult.failure(f"{type(exc).__name__}: {exc}")
    return ToolResult.success(
        f"{output}\nScreenshot path: {path}" if path.exists() else output,
        path=str(path),
    )


def browser_tools() -> list[ToolSpec]:
    """Model-visible tools backed by the Playwright MCP bridge."""
    simple: list[tuple[str, str, dict[str, Any], list[str]]] = [
        (
            "browser_tabs",
            "List, open, select, or close tabs in Spidy's own controlled Chromium. Use action='list' FIRST for any browser request. This cannot see the user's existing Firefox/Zen tabs.",
            object_schema(
                {
                    "action": string_prop("list | new | select | close", enum=["list", "new", "select", "close"]),
                    "index": integer_prop("Tab index for select/close"),
                    "url": string_prop("URL for action='new'"),
                },
                ["action"],
            ),
            ["action"],
        ),
        (
            "browser_navigate",
            "Navigate the current browser tab to a URL.",
            object_schema({"url": string_prop("http(s) URL to open")}, ["url"]),
            ["url"],
        ),
        (
            "browser_snapshot",
            "Capture the accessibility snapshot of the current page (preferred over screenshots).",
            object_schema({}),
            [],
        ),
        (
            "browser_click",
            "Click an element using the exact target reference from browser_snapshot.",
            object_schema(
                {
                    "element": string_prop("Human-readable element description"),
                    "target": string_prop("Exact target reference or unique selector"),
                },
                ["target"],
            ),
            ["target"],
        ),
        (
            "browser_type",
            "Type text into an element using the target reference from browser_snapshot.",
            object_schema(
                {
                    "element": string_prop("Human-readable element description"),
                    "target": string_prop("Exact target reference or unique selector"),
                    "text": string_prop("Text to type"),
                    "submit": boolean_prop("Press Enter after typing"),
                },
                ["target", "text"],
            ),
            ["target", "text"],
        ),
        (
            "browser_press_key",
            "Press a keyboard key in the browser, e.g. Enter, Tab, ArrowLeft.",
            object_schema({"key": string_prop("Key name or character")}, ["key"]),
            ["key"],
        ),
        (
            "browser_find",
            "Find text or a regex in the current page snapshot.",
            object_schema(
                {
                    "text": string_prop("Plain text to search for"),
                    "regex": string_prop("Regular expression (alternative to text)"),
                }
            ),
            [],
        ),
        (
            "browser_evaluate",
            "Run a JavaScript function in the current page (read DOM or interact).",
            object_schema(
                {
                    "function": string_prop("JavaScript function expression"),
                    "target": string_prop("Optional element reference"),
                },
                ["function"],
            ),
            ["function"],
        ),
    ]

    specs: list[ToolSpec] = []
    for name, description, parameters, _required in simple:
        specs.append(
            ToolSpec(
                name=name,
                description=description,
                parameters=parameters,
                handler=forward_handler(name),
                permission="browser",
                max_output_chars=30_000,
            )
        )
    specs.append(
        ToolSpec(
            name="browser_screenshot",
            description="Screenshot the current browser page and save the PNG inside the workspace.",
            parameters=object_schema(
                {
                    "filename": string_prop("Workspace-relative PNG path"),
                    "full_page": boolean_prop("Capture the full page"),
                    "scale": string_prop("css|device|dpr"),
                }
            ),
            handler=browser_screenshot_tool,
            permission="browser",
            max_output_chars=4_000,
        )
    )
    return specs


__all__ = [
    "PlaywrightBridge",
    "browser_call",
    "browser_tools",
    "bridge",
]
