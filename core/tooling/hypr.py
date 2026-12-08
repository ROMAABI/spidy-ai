"""Shared Hyprland window queries and fullscreen_state helpers."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Awaitable, Callable

ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]+$")

Runner = Callable[..., Awaitable[tuple[int, str, str]]]


async def run_hypr(args: list[str], timeout: int = 15) -> tuple[int, str, str]:
    """Run a hyprctl command without invoking a shell."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        out, err = await proc.communicate()
        return 124, out.decode(errors="replace"), "command timed out"
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace").strip(),
        err.decode("utf-8", errors="replace").strip(),
    )


async def hypr_clients(runner: Runner = run_hypr) -> list[dict[str, Any]]:
    code, out, _ = await runner(["hyprctl", "-j", "clients"], timeout=15)
    if code or not out:
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    return [dict(item) for item in data if isinstance(item, dict)] if isinstance(data, list) else []


async def hypr_client(address: str, runner: Runner = run_hypr) -> dict[str, Any] | None:
    target = address.lower()
    for client in await hypr_clients(runner=runner):
        if str(client.get("address") or "").lower() == target:
            return client
    return None


async def hypr_active_window(runner: Runner = run_hypr) -> dict[str, Any]:
    code, out, _ = await runner(["hyprctl", "-j", "activewindow"], timeout=15)
    if code or not out:
        return {}
    try:
        data = json.loads(out)
    except ValueError:
        return {}
    return dict(data) if isinstance(data, dict) else {}


async def set_fullscreen_state(
    state: int,
    *,
    address: str | None = None,
    wait_seconds: float = 0.5,
    runner: Runner = run_hypr,
    client_getter: Callable[[str], Awaitable[dict[str, Any] | None]] | None = None,
    timeout: int = 10,
) -> tuple[bool, bool, dict[str, Any] | None, str]:
    """Dispatch HyprLua fullscreen_state and post-check the updated window.

    Returns ``(dispatched_ok, state_confirmed, window_dict, output_or_error)``.
    Targets ``hl.get_window('address:...')`` when ``address`` is provided so focus
    is preserved, or ``hl.get_active_window()`` otherwise.
    """
    target_expr = (
        f"local w=hl.get_window('address:{address}'); "
        if address
        else "local w=hl.get_active_window(); "
    )
    expression = (
        f"{target_expr}"
        f"hl.dispatch(hl.dsp.window.fullscreen_state("
        f"{{internal={state}, client={state}, window=w}}))"
    )
    code, out, err = await runner(["hyprctl", "eval", expression], timeout=timeout)
    if code:
        return False, False, None, err or out
    if wait_seconds > 0:
        await asyncio.sleep(wait_seconds)
    if address:
        updated = await (
            client_getter(address) if client_getter is not None else hypr_client(address, runner=runner)
        )
    else:
        updated = await hypr_active_window(runner=runner)
    confirmed = bool(updated) and int((updated or {}).get("fullscreen") or 0) == state
    return True, confirmed, updated, out


__all__ = [
    "ADDRESS_RE",
    "hypr_active_window",
    "hypr_client",
    "hypr_clients",
    "run_hypr",
    "set_fullscreen_state",
]
