# ◆ SPIDY AI — NVIDIA NIM Brain + Coding Agent in Your Terminal

> Your coding assistant deserves better than a raw `curl` loop.
> **Chat, code, search the web, and run an autonomous ReAct agent using Crosshair AI's NVIDIA NIM brain. Sessions and files stay on your machine.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue?style=for-the-badge)](https://www.python.org/)
[![OpenTUI](https://img.shields.io/badge/OpenTUI-Bun_%2B_Solid-orange?style=for-the-badge)](https://github.com/sst/opentui)
[![NIM Brain](https://img.shields.io/badge/NVIDIA_NIM-Crosshair_AI-green?style=for-the-badge)](#brain-nvidia-nim-same-as-crosshair-ai)
[![Agent](https://img.shields.io/badge/agent-ReAct_tools-success?style=for-the-badge)](#-coding-agent-mode)
[![Search](https://img.shields.io/badge/search-SearXNG_RAG-cyan?style=for-the-badge)](#-web-search--rag-pipeline)
[![Themes](https://img.shields.io/badge/themes-7_built--in-blueviolet?style=for-the-badge)](#-themes)

> Operating contract: [UNFILTERED_SYSTEM_PROMPT.md](UNFILTERED_SYSTEM_PROMPT.md) · Verified capability baseline: [docs/CAPABILITY_AUDIT.md](docs/CAPABILITY_AUDIT.md) · Web UI design: [docs/design/spidy_ai_voice_assistant.html](docs/design/spidy_ai_voice_assistant.html)

---

## Why SPIDY? Why is it useful?

| Pain with cloud chatbots / raw `llama-server` | What SPIDY gives you |
|---|---|
| Monthly subscriptions, per-token billing | **Reuse Crosshair AI's existing NVIDIA NIM key — no separate model download or GPU.** |
| Code / docs leave your machine | **Sessions, files and agent edits stay on your machine.** Only prompts go to NIM; web search can stay on your LAN via SearXNG. |
| A raw API client has no history, no UI, no markdown | **Full TUI:** streaming markdown, code blocks with copy button, sidebar sessions, SQLite history. |
| Copy-pasting code between chatbot and editor | **Autonomous coding agent** that reads/writes/edits/greps/runs commands *inside your repo*. |
| Local models go stale (no 2026 knowledge) | **Privacy RAG:** auto-detects realtime questions → SearXNG → Jina Reader / Wikipedia → grounded answer with sources. |
| Boring black terminal | **7 themes**, command palette, autocomplete, `Ctrl+B` sidebar. |

**Use it for:**
- Daily driver coding assistant that works on a thin laptop — no local GPU needed
- Refactoring, scaffolding, and running tests without leaving the terminal
- Research with citations without giving queries to Google
- Demos on low-end hardware — the heavy Nemotron model runs on NVIDIA NIM

---

## 🎬 Demo

[![Watch demo](assets/demo.gif)](assets/demo.mp4)

> **Above:** auto-playing preview. Click it (or open [`assets/demo.mp4`](assets/demo.mp4)) for the full-quality video.
> Launch → welcome → agent writes code → theme switch.

---

## 📸 Screenshots

| Launch | Welcome |
|---|---|
| ![CLI launch](assets/00-cli-launch.png) | ![Welcome](assets/01-welcome.png) |

| Agent tools in action | Code response with copy |
|---|---|
| ![Agent tools](assets/02-agent-tools.png) | ![Code response](assets/03-code-response.png) |

| Theme: Tokyo Night | Theme: Cyberpunk | Theme: Nord |
|---|---|---|
| ![Tokyo Night](assets/04-tokyo-night.png) | ![Cyberpunk](assets/05-cyberpunk.png) | ![Nord](assets/06-nord.png) |

Switch anytime: `/theme cyberpunk`

---

## ✨ Features

- **💬 Chat mode** — token streaming, `⚡ Xs` timing badge, rich markdown, `❐ Copy` / `Ctrl+Y`
- **🤖 Agent mode** — multi-turn ReAct loop, auto intent-detect (`create a script`, `run pytest`…) or `/mode agent`
  - Tools: `read_file` · `write_file` · `edit_file` · `list_dir` (50 entries, non-recursive) · `grep_search` · `run_command` · `web_search` · `webfetch`
  - Browser: `browser_tabs` · `browser_navigate` · `browser_snapshot` · `browser_click` · `browser_type` · `browser_press_key` · `browser_find` · `browser_evaluate` · `browser_screenshot` (Playwright MCP bridge)
  - Your Firefox/Zen: `zen_open` · `zen_tabs` · `zen_navigate` · `zen_eval` · `zen_play` · `zen_screenshot` (WebDriver BiDi on port 6001; Zen-first, Chromium fallback). Instant `play <thing>` uses a lazy, idle-exiting session daemon that owns the BiDi session and reuses one tab, so the video stays after the reply and no extra window opens. **Zen must start with BiDi enabled** — see [Zen BiDi setup](#zen-bidi-setup) below; a flag passed to an already-running Zen is ignored.
  - Desktop: `gui_key` · `gui_type` · `gui_mouse` · `gui_click` · `gui_screenshot` · `window_list` · `window_focus` · `window_close` · `window_manage` · `clipboard_read` · `clipboard_write` · `ocr` · `process_list` · `process_signal` · `system_info`
  - Live screen: `get_screen_state` (memory-only keyframes or OCR fallback) · `screen_record` (temporary recordings, auto-deleted unless `keep=true`)
  - Audio: `audio` (volume/mute/streams with confirmation guards) · `notify` (rate-limited desktop notifications)
  - Tool count: 52 registered tools (verify with `python -c "from core.tooling import build_default_registry; print(len(build_default_registry().names()))"`).
  - Sandboxed to `workspace_dir` (default `~` — your home), path-escape blocked; credential dirs (`.ssh`, `.secrets`, …) are denied
- **🖼 Attachments** — images/videos/PDF/text/code via `/attach`, `Ctrl+O` picker, drag-style paste, or `Ctrl+V` clipboard image/text; multimodal handled by the NVIDIA NIM VLM when available
- **🔍 Web Search RAG** — query rewrite from chat history, intent routing, entity relevance gate, local SearXNG → public fallback → DuckDuckGo, retailer pages for availability, Jina Reader / direct fetch deep-read → grounded answer with sources
- **🛑 Cancellation** — `Ctrl+C`, `/stop`, or `Ctrl+X s` cancels the active turn; queued messages continue
- **🎨 7 themes** — `tokyo-night` (default), `dracula`, `deep-purple`, `nord`, `cyberpunk`, `emerald`, `system` (transparent)
- **🕸 SPIDY wordmark** — the SVG design in `docs/design/` drives the web UI; the exact 36-column ASCII wordmark is shared by `spidy_anim.py` and the OpenTUI client, with the rose → magenta → indigo gradient and shimmer
- **🕷 Working animations** — the OpenTUI client shows spider/silk scenes driven by live agent phases; `spidy_anim.py` provides the same renderers as pure Rich (`--still` / `--bench`)
- **🧠 Context window** — set to the model's capability: `1,000,000` tokens for Nemotron-3-Ultra; auto-compacts at 80%, `/context` overrides
- **👤 User profile RAG** — `~/.config/spidy/profile.md` is injected into every chat and agent prompt (local only, never committed). Path and `as_of` date come from `[memory]` in `config.toml`.
- **⏰ Scheduled automations (Nod-style)** — create recurring jobs with `automation_create` (interval or cron) and steps like shell/webfetch/notify/tts; a local scheduler runs them while Spidy is on, and every run is logged. Set `SPIDY_NO_SCHEDULER=1` to disable.
- **⚡ Instant laptop commands** — "open firefox", "volume up", "mute", "brightness down", "screenshot", "lock screen", "how's my RAM", "disk", "play/pause", "play X on YouTube/Spotify/SoundCloud" or any URL (plays in your Zen browser first, falling back to Chromium — see the `browser-media` skill) run locally with **no model round-trip** (launch commands reply in ~1ms; replies include timing). Everything else falls through to the NIM agent.
- **🔊 Voice output** — replies are spoken **while they stream**, sentence by sentence, with `edge-tts` using the Tamil **Pallavi** voice (`ta-IN-PallaviNeural`). A software gain stage (`tts.boost`, default `2.5`) makes the speech clearly louder than edge-tts' own `+100%` ceiling, with a limiter so peaks never clip. Sentences queue through a single player — a new turn stops the previous speech instead of talking over itself. Toggle with your Hyprland **ALT+S** binding (now mapped to Spidy) or `/tts on|off` (speaker button in the web UI). **ALT+V** runs Spidy voice input (auto-detect Tamil/English, types into the focused composer). Configure `[tts]` in `config.toml` (`enabled`, `voice`, `executable`). Requires `~/.venv/tts` with `edge-tts` and `mpv` for the terminal client.
- **🧠 NVIDIA NIM brain** — Crosshair AI's Nemotron models and key, no local model or GPU needed
- **🌐 Web UI** — the same server serves a browser app: `/web` or `Ctrl+W` prints a one-time pairing link; chats are shared with the TUI
- **📁 Sessions** — SQLite, auto-titles, search, rename/delete, fresh `New chat` on launch, `--continue` to resume, message queue
- **⌨️ Power UX** — `/` autocomplete, `Ctrl+P` palette, responsive `Ctrl+B` sidebar, `Ctrl+N/L/Y/C/D`, spider/silk live agent status

---

## 🚀 Quickstart (5 minutes)

```bash
# 1. Clone + install
git clone https://github.com/ROMAABI/spidy-ai.git spidy
cd spidy
pip install -e .

# 2. Launch — no local model or llama.cpp server needed
spidy
# or: python main.py
```

Spidy automatically uses the same NVIDIA NIM brain as Crosshair AI:
`nvidia/nemotron-3-ultra-550b-a55b` (with Crosshair's fallback models). The API
key is read from `NVIDIA_API_KEY`, `SPIDY_NVIDIA_API_KEY`, Crosshair AI's
`~/.config/crosshair-ai/config.toml`, or its system-keyring entry. It is never
saved to Spidy's config.

You should see the welcome screen (`assets/01-welcome.png`). Type `hello` → streaming reply. Done.

---

## 📦 Installation — full guide

### Prerequisites

| Need | Version / notes |
|---|---|
| Python | 3.11+ (`python3 --version`) |
| Bun | For the OpenTUI client; installed on first launch from `scripts/install_tui_deps.sh` |
| NVIDIA NIM API key | Reused from Crosshair AI, or set `SPIDY_NVIDIA_API_KEY` / `NVIDIA_API_KEY` |
| Docker / Podman | *Optional*, only for private SearXNG search |
| `wl-copy` / `xclip` | *Optional*, for `/copy` on Wayland / X11 |

### Option A — venv (recommended)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -U pip
pip install -e .
spidy --help          # Bun deps for tui-ts/ are installed on first launch
```

### Option B — user install

```bash
pip install --user -e .
```

### Brain: NVIDIA NIM (same as Crosshair AI)

Spidy's brain is hosted, not local. It reads Crosshair AI's
`~/.config/crosshair-ai/settings.json` for the model order and sampling values,
then uses `https://integrate.api.nvidia.com/v1` with the primary model:

1. `nvidia/nemotron-3-ultra-550b-a55b`
2. `nvidia/nemotron-3.5-super-vl-120b-a12b`
3. `nvidia/nemotron-3.5-lightning-30b-a3b`
4. `nvidia/nemotron-3.5-bolt-e4b`
5. `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`

Switch any of them live with `spidy model <name>` or `/model <name>`. No GGUF
download, no `llama-server`, no local GPU/RAM cost.

### Legacy local brain (opt-in, not the default)

A local llama.cpp server is only used if you explicitly ask for it:

```bash
SPIDY_BRAIN=local SPIDY_BASE_URL=http://127.0.0.1:8080 spidy
```

In that mode you must run `llama-server` yourself and place weights in
`models/`. It is kept for offline experiments; the default brain is NIM.

### (Optional) Private web search with SearXNG

Without this, SPIDY still falls back to public SearXNG / Wikipedia / DuckDuckGo. With it, queries never leave your LAN.

```bash
./scripts/run_searxng.sh
# → http://localhost:8888
# In-app: /websearch status
```

Script does: detect `docker`/`podman` → generate `searxng/settings.yml` (secret + `json` format) → run `searxng/searxng:latest` on `8888` with public DNS (`8.8.8.8`, `1.1.1.1`) so the container can resolve search engines. Check with `/websearch status`.

---

## 🖥️ Usage

### Launch

```bash
spidy                  # OpenTUI client (Bun + Solid)
python main.py               # same, without install
spidy -s <session_id>  # open a specific session
spidy --continue       # open the last session (default: fresh New chat)
spidy -m <model_name>  # start with specific model
```

`spidy` starts the shared server (`core/webui.py`) and hands the terminal
to the OpenTUI client in `tui-ts/` (Bun + Solid). On first launch
`scripts/install_tui_deps.sh` installs the Bun dependencies (and again whenever
`bun.lock` changes); the launch stops with an error if Bun is missing or the
install fails. The client pairs with the server using a one-time link, then
talks to the same `/api` routes the web UI uses, so terminal and browser share
sessions. The server exposes `/api/agent` (SSE), tool permissions and the
provider catalog, so the client has agent mode, tool calls and approval prompts.
OpenTUI is the only terminal UI; the Python Textual TUI has been removed.

### Web UI (paired, OpenCode-style)

```bash
spidy                 # then type /web (or press Ctrl+W)
spidy web             # standalone: prints "Pair: http://127.0.0.1:47317/pair?token=…"
```

The TUI starts a local server that serves the React app from `web/dist` and the
`/api` routes from `core/webui.py`; `/web` (or `Ctrl+W`) mints a one-time
pairing link: `/web` opens it in your browser, and the OpenTUI client shows
it above the chat (click it to copy). Links work once and expire after five minutes;
opening one sets an `HttpOnly` session cookie (30 days) and redirects to the app. The browser and the terminal
share one SQLite session store, so chats started in either show up in both. The
web UI is chat-only (Agent mode stays in the TUI) and shares the active NIM model with the TUI.

### CLI reference

| Command | What it does |
|---|---|
| `spidy` | Open the OpenTUI client (uses the NVIDIA NIM brain automatically) |
| `spidy models` | Table of NVIDIA NIM models + which is active |
| `spidy model [name]` | No arg = list; with arg = switch active model |
| `spidy switch <name>` | Switch active model alias |
| `spidy web` | Serve the web UI and print a one-time pairing link (`--port`, `--host`, `--open/--no-open`) |
| `spidy sessions` | List saved sessions (`id  title  updated_at`) |
| `spidy config` | Print resolved config as JSON |

Flags: `--session/-s <id>`, `--continue/-c`, `--model/-m <name>`.

Every launch opens an empty `New chat` (landing screen); old sessions stay in
the sidebar. Use `--continue` to reopen the last conversation. `Ctrl+N` starts
another empty chat without creating a DB row until the first message is sent.

### In-app slash commands

| Command | Example |
|---|---|
| `/help` | cheatsheet |
| `/mode [chat\|agent]` | `/mode agent` — force coding agent |
| `/agent [on\|off\|status\|dir <path>]` | `/agent dir ~/projects/myapp` — set sandbox |
| `/web` | open the web UI in a browser (pairing link, shared sessions) |
| `/websearch [on\|off\|status\|test <q>\|url <url>]` | `/websearch test latest OpenTUI release` |
| `/theme [name]` | `/theme opencode`, `/theme violet`, `/theme dark`, `/theme light`, `/theme system` (OpenTUI) |
| `/tts [on\|off]` | `/tts on` — speak replies with the Tamil Pallavi voice |
| `/model [name]` | `/model nvidia/nemotron-3.5-lightning-30b-a3b` |
| `/sidebar [show\|hide\|toggle]` | sidebar nav |
| `/copy` | copy last reply |
| `/clear` · `/new` · `/delete` · `/history` | manage view / sessions |
| `/attach [path]` | attach an image/video/PDF/text file (no arg opens picker) |
| `/stop` | cancel the running agent turn |
| `/logs` | tail `~/.local/state/spidy/server.log` in a panel |
| `/rename <name>` · `/stats` · `/config` | rename / token stats / dump config |
| `/system [text]` | show or set the chat system prompt (OpenTUI) |
| `/exit` | quit |

Type `/` for autocomplete, or `Ctrl+P` for palette.

### OpenTUI keyboard shortcuts

| Key | Action |
|---|---|
| `Enter` | Send |
| `Shift+Enter` | Newline |
| `Tab` | Switch chat / agent mode (completes commands or `/attach` paths while the palette/path list is open) |
| `Ctrl+X` then `n` | New session |
| `Ctrl+X` then `s` | Stop the active turn |
| `Ctrl+X` then `l` | Server log panel |
| `Ctrl+X` then `m` | Model picker |
| `Ctrl+X` then `t` | Theme picker |
| `Ctrl+X` then `a` | Switch chat / agent mode |
| `Ctrl+X` then `b` | Toggle sidebar |
| `Ctrl+X` then `h` | Commands & keys |
| `Ctrl+X` then `q` | Quit |
| `Ctrl+O` | File picker / attach |
| `Ctrl+V` | Paste clipboard text, or attach a clipboard image when one is present (`wl-paste` / `xclip`) |
| `Ctrl+U` | Clear the message queue |
| `Ctrl+P` | Command palette (`/`) |
| `Ctrl+B` | Toggle sidebar (hidden below 120 cols; overlay when manually opened narrow) |
| `Ctrl+N` | New session |
| `Ctrl+L` | Clear session |
| `Ctrl+T` | Theme picker |
| `Ctrl+K` | Pick a provider model |
| `Ctrl+Y` | Copy last reply (OSC 52) |
| `Ctrl+W` | Pair a browser |
| `Ctrl+C` | Cancel the running turn (never exits the TUI) |
| `Ctrl+D` / `Ctrl+Q` | Quit |
| `F1` | Commands & keys |

The OpenTUI client has its own theme model (`/theme`): names `opencode`,
`violet`, `cyan`, `emerald`, `system`, plus `mode` `system` (follow the
terminal's light/dark appearance), `dark` or `light`. The `system` theme reads
the terminal palette over OSC and repaints when the terminal changes; choices
are saved in `~/.config/spidy/tui-ts.json`.

The same file holds the editable system prompt and sampling defaults:
```json
{
  "systemPrompt": "",
  "sampling": { "temperature": 0.6, "top_p": 0.9, "repeat_penalty": 1.1, "no_think": true }
}
```
`/system <text>` updates `systemPrompt`. Sampling is sent to NVIDIA NIM;
`no_think` asks the model to keep its reasoning channel quiet for casual chat.

### Providers

NVIDIA NIM is the default brain and the first entry in the model picker; its
model order comes from Crosshair AI. Extra OpenAI-compatible endpoints (Ollama,
LM Studio, a local llama.cpp instance) can still be declared with a JSON array:

```bash
export SPIDY_PROVIDERS='[
  {"id":"ollama","name":"Ollama","base_url":"http://127.0.0.1:11434",
   "models":["qwen2.5-coder:7b"]}
]'
spidy
```

`GET /api/providers` returns the catalog (`default`, `active`, `providers[]`
with `is_default`); `POST /api/models {"provider":"ollama","name":"…"}` points
the client at that endpoint and saves `base_url` + `model`. The picker groups
models by provider; `Ctrl+K` or `/model` opens it.

## 🖼 Attachments & multimodal input

Attach files with `/attach <path>` (Tab completes paths), `Ctrl+O` (file picker),
or by pasting one or more file paths into the composer (quoted, escaped, or
`file://` URIs). `Ctrl+V` pastes clipboard text and attaches a clipboard image
when one is present (`wl-paste` on Wayland, `xclip` on X11). Up to 8 files,
20 MB each; chips appear above the input and Backspace on an empty prompt removes
the last chip. Terminals that send bracketed paste (middle click, Ctrl+Shift+V)
insert text directly.

| Type | Handling |
|---|---|
| Images (`png/jpg/webp/gif`) | Resized to ≤1024 px, sent as OpenAI `image_url` data URIs. Requires a vision-capable NIM model such as `nvidia/nemotron-3.5-super-vl-120b-a12b`. |
| Video (`mp4/mov/webm/…`) | `ffmpeg` samples up to 8 frames (768 px, ~1/s, evenly spaced for longer clips) and sends them in order with a note like “These are 8 frames sampled from a video of duration 10.0 seconds”. Audio is skipped for now. If `ffmpeg` is missing: `sudo pacman -S ffmpeg`. |
| PDF | `pdftotext` extracts text (`sudo pacman -S poppler` if missing). |
| Text/code | Quoted context block with filename, capped at ~6000 tokens. |

Stored copies live in `~/.local/share/spidy/attachments/<session_id>/` and the
DB keeps the references, so reopening a session restores the chips. Image data
is only re-sent for the last two turns; older attachments become `[image: name]`
markers to save context. The status bar uses the server's real `prompt_n`
(including cached prompt tokens) so image tokens count toward `ctx`.

In the transcript, the user message shows name/size/type chips. Inline previews
use the kitty graphics protocol when available, then colorless `chafa` art, then
a text-only chip. Nothing is drawn that can shift the composer layout.

Vision needs a VLM NIM model (for example
`nvidia/nemotron-3.5-super-vl-120b-a12b`). Pick one with `/model` or
`spidy model <name>`. With a text-only model, attaching an image/video returns
a clear error instead of silently dropping it. Works in chat and agent mode,
with web search on or off.

---

## 🤖 Coding Agent Mode — with examples

Trigger: `/mode agent`, `/agent on`, or just ask something code-ish.

**Tools the model can call:**

| Tool | Signature |
|---|---|
| `read_file` | `(path, start_line?, end_line?)` — line-numbered view |
| `write_file` | `(path, content)` — create/overwrite, makes parent dirs |
| `edit_file` | `(path, old_str, new_str)` — exact match, rejects ambiguous |
| `list_dir` | `(path=".")` — max 50 entries, non-recursive |
| `grep_search` | `(query, path=".")` — `rg` if present, Python fallback |
| `run_command` | `(command, timeout=30)` — bash in workspace, stdout/stderr capped |
| `web_search` | `(query, top_n?)` — current facts, prices, availability, news; retailer domains preferred |
| `webfetch` | `(url, format?)` — fetch an HTTP(S) page as readable text; content is untrusted data |

**Try:**

```
> /mode agent
> create a python CLI snake.py with argparse --length and run it
> search for "def stream_chat" and add retry logic
> run pytest -q and fix failures
> /agent dir ~/projects/myapp
```

Safety: paths are resolved against workspace root (home by default) — `../..` above it is rejected, and credential dirs (`.ssh`, `.secrets`, `.gnupg`, `.aws`) are blocked. `run_command` refuses a denylist (`rm -rf /`, `mkfs`, fork bombs…) and times out. For untrusted repos, review diffs (`git diff`) before `/exit`.

---

## 🔍 Web Search & RAG pipeline — with examples

```
> /websearch on
> who is the current chief minister of Tamil Nadu?
> latest OpenTUI release notes?
> /websearch test OpenTUI python TUI
```

Flow (`core/orchestrator.py` + `core/research.py`):

1. `decide_search` — regex heuristics (latest/current/price/buy/availability/“do you know”) + LLM judge. Follow-ups are rewritten into standalone keyword queries using chat history; the final query is logged.
2. Local SearXNG `:8888` (12s timeout, one retry) → public instances → DuckDuckGo; price/buy questions use `general,shopping`, retailer/review domains are preferred and Wikipedia is excluded.
3. Entity relevance gate: the main entity must appear in a title/snippet; fewer than 2 hits triggers one broader search, then an explicit “Couldn't find reliable results for X”.
4. For availability questions the Amazon/Flipkart search pages are fetched directly and linked. Deep-read top pages via Jina Reader with direct-page fallback (Cloudflare blocks are reported).
5. `format_context` provides fetched page text, published dates and domains; answers open with the fact, include prices in ₹ with variant/seller/date and 2-3 buy domains. Sources show only pages actually used.

Manage: `/websearch status|off|url http://my-searxng:8888`. Resolved region comes from
`[search].region` / `SPIDY_REGION` (default India); current month/year is added to
time-sensitive queries.

---

## ⚙️ Configuration

Resolved order: `defaults` → config file → env vars → Crosshair AI settings/keyring.

**File:** Linux `~/.config/spidy/config.toml`, macOS `~/Library/Application Support/spidy/config.toml` (`utils/paths.py` via `platformdirs`).

```toml
[brain]
provider = "nim"        # nim | local
model = "nvidia/nemotron-3-ultra-550b-a55b"

[server]
base_url = "https://integrate.api.nvidia.com/v1"

[model]
temperature = 0.2

[ui]
title = "Spidy AI"
name = "Abi"
theme = "tokyo-night"   # tokyo-night|dracula|deep-purple|nord|cyberpunk|emerald|system

[search]
searxng_url = "http://localhost:8888"
deep_read = true
region = "India"          # added to price/latest/best queries

[agent]
enabled = true
workspace_dir = "~"
max_steps = 0          # 0 = no tool-step cap; loop guards still stop runaway calls
confirm_commands = false

[window_manage]
blocklist = ["zen", "zen-browser"]  # refused unless override=true with explicit approval

[mcp]
enabled = true
config = ".spidy/mcp.json"

[screen_watcher]
enabled = true           # task-scoped live frames, memory only
vision = true            # false => OCR text fallback
fps = 2
seconds = 10
max_width = 1280
task_timeout = 600
blocklist = ["keepassxc", "bitwarden", "1password", "password", "sign in", "login", "bank", "zoom", "meet.google.com", "microsoft teams"]

[screen_record]
enabled = true

[audio]
max_volume = 100

[notify]
max_per_minute = 5

[voice_input]
enabled = false          # push-to-talk; mic opens only while hotkey is held
hotkey = "ALT+SHIFT+V"
max_seconds = 15
```

### Zen BiDi setup

Zen control needs Firefox's WebDriver BiDi server on port 6001. The flag only
works when Zen **starts** — passing it to an already-running Zen is ignored, so
the Zen tools will fail with `ECONNREFUSED 127.0.0.1:6001` until Zen is relaunched.
Add this to `~/.config/zen/5ip0wwl8.Default Profile/user.js` so every launch
starts the remote agent automatically:

```js
user_pref("remote.enabled", true);
user_pref("remote.active-protocols", 3);
user_pref("remote.port", 6001);
user_pref("remote.allow.origins", "*");
user_pref("remote.allow.hosts", "127.0.0.1");
```

At the next convenient Zen restart, launch once with:

```bash
MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1 zen-browser --remote-debugging-port 6001 --remote-allow-origins '*'
```

After that, port 6001 comes up on every launch and `play <thing> in Zen` runs in
Zen without waking Chromium. Spidy never kills or force-restarts Zen — it asks
you first if the port is missing.

| Env var | Overrides |
|---|---|
| `SPIDY_BRAIN` | `nim` (default) or `local` (legacy opt-in) |
| `SPIDY_NVIDIA_API_KEY` | NVIDIA NIM key (also `NVIDIA_API_KEY`) |
| `SPIDY_CROSSHAIR_CONFIG_DIR` | path to Crosshair AI config (default `~/.config/crosshair-ai`) |
| `SPIDY_BASE_URL` | explicit endpoint; forces legacy local mode unless it is the NIM URL |
| `SPIDY_MODEL` | model name (else Crosshair AI's first model) |
| `SPIDY_THEME` | theme |
| `SPIDY_AGENT_MODE` | `1/true/yes/on` |
| `SPIDY_WORKSPACE` | workspace dir |
| `SPIDY_TTS` | `1/true/yes/on` to enable spoken replies |
| `SPIDY_TTS_VOICE` | edge-tts voice (default `ta-IN-PallaviNeural`) |
| `SPIDY_TTS_RATE` | speech rate (default `+30%`) |
| `SPIDY_TTS_VOLUME` | synthetic voice gain (default `+100%`) |
| `SPIDY_TTS_BIN` | path to `edge-tts` executable |
| `SEARXNG_URL` | search URL |
| `SPIDY_REGION` | user region for price/latest queries |
| `SPIDY_TUI_DEBUG_LOG` | resize/debug log path (default `~/.local/state/spidy/tui-debug.log`) |

Sessions DB lives in platform data dir (`sessions.sqlite3`, auto-created, empty sessions pruned).

---

## 🧱 Project structure

```
spidy/
├── assets/                 # README screenshots + demo.mp4
├── app/
│   ├── cli.py              # typer entrypoint, server ensure, models/sessions/config cmds
│   └── lifecycle.py        # /health, /v1/models detect, pgrep + SIGTERM cleanup
├── config/
│   ├── defaults.toml
│   └── settings.py         # load/save, env resolution
├── core/
│   ├── agent.py            # ReAct loop (thought → parse_tool_calls → execute → observe)
│   ├── tools.py            # WorkspaceTools + XML/JSON tool parser + system prompt
│   ├── nim.py              # NIM endpoint, Crosshair model order + key resolution
│   ├── client.py           # OpenAI/NIM streaming; legacy /completion fallback
│   ├── orchestrator.py     # realtime heuristics + judge prompt + query candidates
│   ├── research.py         # SearXNG / DDG / Jina Reader + query rewrite + relevance gate
│   ├── attachments.py      # image/video/PDF/text preprocessing + data URIs
│   ├── commands.py         # /command parser + help text
│   └── titles.py           # auto session titles + background worker
├── models/
│   ├── registry.py         # legacy local GGUF discovery + alias map
│   └── *.gguf              # (gitignored) your weights
├── sessions/
│   ├── schema.py
│   └── store.py            # SQLite sessions/messages
├── tui-ts/                 # OpenTUI client (Bun + Solid)
│   ├── src/app.tsx         # shell, keyboard dispatcher, overlays, command palette
│   ├── src/chat.ts         # sessions, streaming, attachments, cancel/queue
│   ├── src/attachments.ts  # path paste, chips, kitty/chafa preview helpers
│   └── src/components/     # composer, sidebar, message cards, spider/silk status
├── searxng/settings.yml    # generated by script (gitignored secret)
├── scripts/run_searxng.sh
├── main.py                 # python main.py shortcut
└── pyproject.toml
```

---

## 🛠️ Troubleshooting & FAQ

| Symptom | Fix |
|---|---|
| NIM request errors | Set or refresh `SPIDY_NVIDIA_API_KEY` / the Crosshair AI keyring entry, or pick another model from `/model` |
| Empty model list | Check `~/.config/crosshair-ai/settings.json` or set `[brain].model` in `spidy config`; run `spidy models` |
| `/websearch status` → refused | `./scripts/run_searxng.sh`, then `/websearch url http://localhost:8888` |
| `/copy` does nothing | Install `wl-copy` (Wayland) or `xclip` (X11) |
| Garbled theme | `/theme system` for transparent terminal, or try `tokyo-night` |
| Agent writes to wrong folder | `/agent status`, then `/agent dir <correct-path>` |
| `Ctrl+C` / `/stop` does nothing | Cancelling is handled by the app; check `Ctrl+X s`. Resize debug log: `~/.local/state/spidy/tui-debug.log` |
| Image/video attachment rejected | Switch to a vision-capable NIM model: `spidy model nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Video attachment fails | Install ffmpeg: `sudo pacman -S ffmpeg`; PDF needs `sudo pacman -S poppler` |
| `Ctrl+C` cancelled a turn but the reply looks odd | Cancelled partials are marked `stopped` and keep the stats line; resend or `/clear` |
| Where is my data? | `spidy config` shows paths; sessions in platform data dir, attachments in `~/.local/share/spidy/attachments/<session_id>/`, server log in `~/.local/state/spidy/server.log` |

**Does it need internet?** Yes — the NIM brain is hosted. Sessions, files and agent edits stay local; web search can stay on your LAN via SearXNG. Set `SPIDY_BRAIN=local` for a fully offline legacy setup.
**Does it send code anywhere?** No. Model = localhost HTTP. Search = your SearXNG URL.
**GPU needed?** No. 4B Q4 runs on CPU. GPU (`-ngl 99` / CUDA/Metal builds) just speeds it up.
**Which models work?** Any NIM model in Crosshair AI's `model_order`; you can also add one via `[brain].model`.

---

## 🗺️ Roadmap

- [ ] Batched streaming renders in the OpenTUI client
- [ ] Tests for parsers / sandbox / search fallbacks
- [ ] `confirm_commands` approval UI, allowlisted `run_command`
- [ ] Paginated history, token budget meter, stop-words config
- [ ] MCP server + image attachments + multi-workspace

Contributions welcome — open an issue, keep PRs <300 lines, no generated assets in `assets/` beyond the 7 + demo.

---

## 🙏 Credits

- [NVIDIA NIM](https://build.nvidia.com/) — hosted brain (shared with Crosshair AI)
- [llama.cpp](https://github.com/ggml-org/llama.cpp) — optional legacy local brain
- [OpenTUI](https://github.com/sst/opentui) — terminal UI framework
- [SearXNG](https://github.com/searxng/searxng) — metasearch
- [Jina Reader](https://jina.ai/reader/) — clean page extract

License: MIT — see [`LICENSE`](LICENSE). Model weights follow their original licenses.
