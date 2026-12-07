# Spidy capability audit

Date: 2026-12-07 · Host: Arch Linux `7.3.6-arch1-2`, x86_64 · Session: Hyprland 0.57.2 (Wayland)

This is an observed baseline. Every "available" item below was exercised; browser
tab access was attempted and failed, so it is reported as unavailable rather than
assumed. Spidy must still discover tools at runtime — integrations can change.

## Classification

| # | Capability | Status | Evidence / notes |
|---|---|---|---|
| 1 | Operating system access | **AVAILABLE** | Full shell on Arch Linux; `uid=1000(spix)` with `wheel`, `docker`, `input`, `adbusers` groups. |
| 2 | Filesystem permissions | **AVAILABLE** | Shell reads/writes anywhere the user can; `/home` writable, 275 GB free. The `filesystem` MCP server is restricted to its allowed directories, but the shell is not. |
| 3 | Shell execution | **AVAILABLE** | Command execution, scripts, `ps` (345 processes), `systemctl --user`, `hyprctl`. |
| 4 | Browser automation | **AVAILABLE** | Fixed 2026-12-07: `~/.config/opencode/opencode.json` now passes `--browser chromium --executable-path /usr/bin/chromium` to `@playwright/mcp` (`playwright install chrome` is Ubuntu/Debian-only). Verified: `browser_tabs(list)` returned one real tab, `about:blank`. This is a **separate controlled Chromium instance**, not the running Zen browser. |
| 5 | Current browser tab access (Zen) | **NOT AVAILABLE** | Only the automation browser's tabs can be listed. No integration exposes Zen's open tabs, titles, or URLs; no CDP endpoint is listening. Do not invent tab data. |
| 6 | Browser window management | **PARTIALLY AVAILABLE** | `hyprctl clients` lists 5 windows, including `Give Spidy Access Prompt — Zen Browser`, `Spotube`, and `OC | Arch Linux cleanup auditor`. hyprctl can focus/close/move windows, but cannot control Zen's tabs. |
| 7 | Playwright / CDP | **PARTIALLY AVAILABLE** | Playwright MCP works without CDP against its own Chromium. CDP remains **REQUIRES CONFIGURATION** for Zen: no listener on `127.0.0.1:9222` (`provider_unavailable`). Launch Chromium with `--remote-debugging-port=9222` for CDP; Firefox/Zen needs its own bridge (Playwright's `--extension` supports Edge/Chrome only). |
| 8 | MCP server connections | **AVAILABLE** | Configured in `~/.config/opencode/opencode.json`: `rea`, `mongodb`, `filesystem`, `playwright` (fixed), `github`, `gh_grep`, `astra-voice`, `ghidra`, `ida-pro`. Built-ins: `automation`, `opencode`, image/video generation. GitHub PAT auth and NVIDIA NIM key resolution were exercised successfully. No TTS/voice-output tool is exposed. |
| 9 | Desktop GUI automation | **AVAILABLE** | `grim` captured a 1920×1080 PNG; `import` available. `ydotool.service` is enabled and active; `ydotoold` runs as user with socket `/run/user/1000/.ydotool_socket`, and `ydotool debug --help` connected (`fd_daemon_socket: 3`) without setting `YDOTOOL_SOCKET`. `/dev/uinput` is group `input` (user is a member) with the Arch udev `static_node` rule. `xdotool`/`wmctrl` are absent but unnecessary. AT-SPI bus runs, but Python `pyatspi` is not installed. |
| 10 | Application and process management | **AVAILABLE** | Launch/inspect/kill processes, user systemd units, window management via `hyprctl`. |
| 11 | Missing permissions / integrations | **REQUIRES CONFIGURATION** | (a) Zen tab-level access: no CDP/debug bridge exists; (b) keyboard/mouse injection: none (ydotool is already active); (c) accessibility tree: install `pyatspi`; (d) voice output: no TTS integration exists. |

## What must happen before Spidy claims browser access

1. Use the working Playwright bridge (`browser_tabs`, `browser_navigate`, `browser_snapshot`, …).
2. Call it and obtain the real tab count, titles, and URLs of that controlled browser.
3. Only then report browser state. For the user's existing Zen tabs, say explicitly
   that no debug bridge exists (for example: "no CDP endpoint on 127.0.0.1:9222").

The operating contract for this behavior lives in `UNFILTERED_SYSTEM_PROMPT.md`
and is loaded by both chat mode (`tui/app.py`) and agent mode (`core/tools.py`).

The agent registry (`core/tooling/`) exposes these integrations as tools:
`browser_*` (persistent Playwright MCP bridge, separate Chromium), `zen_tabs`
(Firefox RDP `listTabs` against the user's running Zen session on port 6000),
`gui_*` (ydotool), `window_*` (hyprctl), `gui_screenshot` (grim), and
`process_*` / `system_info`. Chat mode still runs the NIM brain through
`NativeToolProvider`; agent mode uses the registry above.

To activate `zen_tabs`: in Zen's `about:config` set `devtools.chrome.enabled=true`
(`devtools.debugger.remote-enabled` is already true), then open the Browser
Toolbox (Ctrl+Alt+Shift+I). That starts the DevTools server on port 6000.
