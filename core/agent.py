"""Hardened agent loop: one provider call per step, structured tool calls."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

from core.client import LlamaClient
from core.compaction import Compactor
from core.permissions import PermissionDenied, PermissionManager, PermissionRule, parse_rule
from core.providers import (
    ContextOverflowError,
    NativeToolsUnsupported,
    ProviderRouter,
    ToolCall,
)
from core.tooling import ToolContext, ToolRegistry, ToolResult, build_default_registry
from core.tooling.types import ToolSpec
from core.tools import WorkspaceTools, build_agent_system_prompt
from utils import runlog

# A search answer that ends with finish_reason=length gets one continuation
# with a generous-enough budget instead of a mid-sentence reply.
SEARCH_ANSWER_MAX_TOKENS = 400
# Tool observations kept in model context (~4 chars/token); the UI still gets
# the full output, collapsed to 15 lines.
CONTEXT_TOOL_OUTPUT_TOKENS = 1500


@dataclass
class AgentEvent:
    type: str
    content: Any


_BLOCKING_FAILURE_MARKERS = (
    "permission denied",
    "access denied",
    "operation not permitted",
    "escapes workspace",
    "timed out",
    "timeout",
    "unknown tool",
    "not allowed",
    "denied",
    "could not start",
    "failed to",
)

_FAILURE_ACK = re.compile(
    r"\b(?:fail(?:ed|ure)?|error|could\s+not|couldn't|unable|denied|"
    r"permission|not\s+possible|did\s+not|didn't|outside\s+the\s+workspace|"
    r"not\s+completed|incomplete)\b",
    re.IGNORECASE,
)

_SUCCESS_CLAIM = re.compile(
    r"\b(?:task|everything|all(?:\s+of\s+it)?|it)\s+(?:is|was|has\s+been)?\s*"
    r"(?:complete|completed|done|finished|successful(?:ly)?)\b"
    r"|\b(?:completed|finished|done|success(?:ful(?:ly)?)?)\b",
    re.IGNORECASE,
)

_NEGATION_BEFORE = re.compile(
    r"(?:\bnot|\bnever|\bno|\bcannot|can't|couldn't|didn't|doesn't|isn't|"
    r"wasn't|\bunable)\s*$",
    re.IGNORECASE,
)

_MUTATING_TOOLS = {"write", "edit", "patch"}
_VERIFYING_TOOLS = {
    "bash",
    "read",
    "grep",
    "glob",
    "list_dir",
    "git_diff",
    "git_status",
    "lsp_diagnostics",
}

# Shell verbs are used to tell "this command changed something" apart from
# "this command only looked at something". Only the leading verb matters.
_SHELL_VERB_ALIASES = {"python3": "python", "pip": "python", "pip3": "python"}
_MUTATING_SHELL_VERBS = {
    "rm", "rmdir", "mkdir", "mv", "cp", "touch", "chmod", "chown", "ln",
    "tee", "tar", "unzip", "zip",
}
# Sub-commands that change state even though the leading verb does not
# ("git commit", "pip install"). A false positive only makes the loop guard
# more lenient, so this set is deliberately generous.
_MUTATING_SUBCOMMANDS = {
    "add", "commit", "install", "uninstall", "update", "upgrade", "checkout",
    "merge", "rebase", "reset", "apply", "stash", "push", "pull", "init",
    "clone", "format", "save", "restore", "clean",
}


class AgentOrchestrator:
    """Executes a multi-step coding agent loop with native or prompt tools."""

    def __init__(
        self,
        client: LlamaClient | None = None,
        tools: WorkspaceTools | None = None,
        max_steps: int = 0,
        confirm_commands: bool = False,
        *,
        settings: Any = None,
        registry: ToolRegistry | None = None,
        permission: PermissionManager | None = None,
        approval: Any = None,
        workspace_dir: str | None = None,
        system_prompt: str | None = None,
        store: Any = None,
        session_id: str | None = None,
        provider_mode: str | None = None,
        parallel_tools: int | None = None,
        tool_timeout: int | None = None,
        compactor: Compactor | None = None,
        skills: Any = None,
        extra_context: str = "",
        sampling: dict[str, float] | None = None,
    ) -> None:
        self.sampling = sampling or {}
        if client is None:
            if settings is None:
                from config.settings import Settings

                settings = Settings()
            client = LlamaClient(settings)
        self.client = client
        self.settings = settings or getattr(client, "settings", None)
        self.store = store
        self.session_id = session_id

        if workspace_dir:
            root = workspace_dir
        elif tools is not None:
            root = tools.root
        elif self.settings is not None:
            root = self.settings.workspace_dir
        else:
            root = "."
        self.workspace = str(root)
        self.tools = tools or WorkspaceTools(root_dir=root)

        self.registry = registry or build_default_registry()
        self.skills = skills
        if skills is not None:
            for spec in getattr(skills, "tool_specs", lambda: [])():
                if self.registry.get(spec.name) is None:
                    self.registry.register(spec)

        # 0 means no tool-step cap. The loop guards below still stop repeated
        # identical calls, idle re-verification, and unresolved failures.
        configured = max_steps if max_steps is not None else getattr(self.settings, "agent_max_steps", 0)
        try:
            self.max_steps = max(0, int(configured))
        except (TypeError, ValueError):
            self.max_steps = 0
        self.screen_watcher = None
        self.task_id = ""
        self.vision = True
        self._last_frame_captured = 0.0
        self.parallel_tools = max(
            1,
            int(
                parallel_tools
                if parallel_tools is not None
                else getattr(self.settings, "agent_parallel_tools", 4)
            ),
        )
        self.tool_timeout = max(
            5,
            int(
                tool_timeout
                if tool_timeout is not None
                else getattr(self.settings, "agent_tool_timeout", 180)
            ),
        )

        if permission is not None:
            self.permission = permission
        else:
            mode = (
                getattr(self.settings, "permission_mode", None)
                or ("ask" if confirm_commands else "auto")
            )
            rules: list[PermissionRule] = []
            for raw in getattr(self.settings, "permission_rules", []) or []:
                try:
                    rules.append(parse_rule(raw))
                except ValueError:
                    continue
            self.permission = PermissionManager(
                mode=mode,
                rules=rules,
                approval=approval,
                session_id=session_id,
            )
        if approval is not None:
            self.permission.approval = approval

        self.provider = ProviderRouter(
            self.settings,
            client,
            mode=provider_mode or getattr(self.settings, "provider", "auto"),
        )

        if compactor is not None:
            self.compactor = compactor
        elif self.settings is not None:
            self.compactor = Compactor(
                client,
                context_limit=getattr(self.settings, "context_limit", 32_768),
                threshold=getattr(self.settings, "compact_threshold", 0.8),
                keep_tokens=getattr(self.settings, "compact_keep_tokens", 4_000),
            )
        else:
            self.compactor = None

        skills_summary = ""
        if skills is not None:
            try:
                skills_summary = skills.summary()
            except Exception:
                skills_summary = ""
        tool_catalog = (
            self.registry.prompt_catalog() if self.provider.mode == "prompt" else ""
        )
        self.system_prompt = system_prompt or build_agent_system_prompt(
            self.workspace,
            tool_catalog,
            skills_summary,
        )
        if extra_context.strip():
            # Web research context rides into the agent's system prompt.
            self.system_prompt = f"{self.system_prompt}\n\n{extra_context.strip()}"
        self._permission_lock = asyncio.Lock()

    # ── Lazy tool-group selection ───────────────────────────────────────

    _LEAKED_TOOL_RE = re.compile(r"<\|(?:tool_call|tool_name|parameter|call)[^>]*\|?>.*", re.DOTALL)

    _GROUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("gui", re.compile(
            r"\b(gui|screen|screenshot|window|windows|hypr|hyprland|mouse|click|double_click|"
            r"right_click|drag|scroll|hotkey|key|type_text|clipboard|paste|copy|ocr|record|"
            r"process|processes|ps|system_info|ram|cpu|disk|battery|brightness|focus|workspace|"
            r"monitor|launch|desktop|open_app|close_app|window_focus|window_manage|kill_process)\b",
            re.IGNORECASE,
        )),
        ("browser", re.compile(
            r"\b(browser|playwright|chromium|chrome|tab|tabs|webpage|website|site|navigate|"
            r"click|form|login|scrape|snapshot|eval|url|https?://|youtube|spotify|soundcloud|"
            r"instagram|linkedin|google|wikipedia)\b|"
            r"\b[a-z0-9-]+\.(?:com|org|net|io|dev|app|in|co|ai)\b",
            re.IGNORECASE,
        )),
        ("zen", re.compile(
            r"\b(zen|zen_|firefox|tab|tabs|browser|youtube|yt|spotify|soundcloud|instagram|"
            r"linkedin|whatsapp|telegram|discord|slack|gmail|mail|message|msg|dm|chat|reply|"
            r"video|reel|reels|play|pause|music|song|fullscreen|fullwidth|unmute|"
            r"watch|https?://)\b|\b[a-z0-9-]+\.(?:com|org|net|io|dev|app|in|co|ai)\b",
            re.IGNORECASE,
        )),
        ("git", re.compile(
            r"\b(git|commit|diff|branch|status|stash|rebase|merge|checkout|staged|unstaged|"
            r"blame|repo|log|pull|push)\b",
            re.IGNORECASE,
        )),
        ("web", re.compile(
            r"\b(web|web_search|webfetch|search|google|wikipedia|weather|localhost|look up|"
            r"fetch|scrape|https?://|price|buy|latest|news|availability)\b|"
            r"\b[a-z0-9-]+\.(?:com|org|net|io|dev|app|in|co|ai)\b",
            re.IGNORECASE,
        )),
        ("lsp", re.compile(
            r"\b(lsp|diagnostic|diagnostics|hover|definition|references|symbols|type error|lint)\b",
            re.IGNORECASE,
        )),
        ("audio", re.compile(
            r"\b(volume|mute|unmute|audio|sound|speaker|mic|brightness)\b",
            re.IGNORECASE,
        )),
        ("notify", re.compile(r"\b(notify|notification|alert|remind)\b", re.IGNORECASE)),
        ("automation", re.compile(
            r"\b(automation|automate|schedule|cron|timer|interval|recurring|nod)\b|"
            r"\b\d+\s*(?:s|sec|secs|second|seconds|m|min|mins|minute|minutes)\s+(?:aprom|after|later)\b",
            re.IGNORECASE,
        )),
    )

    _PREFIX_GROUPS: tuple[tuple[str, str], ...] = (
        ("zen_", "zen"),
        ("browser_", "browser"),
        ("gui_", "gui"),
        ("clipboard_", "gui"),
        ("window_", "gui"),
        ("ocr_", "gui"),
        ("screen_", "gui"),
        ("get_screen_", "gui"),
        ("git_", "git"),
        ("web_", "web"),
        ("lsp_", "lsp"),
        ("audio_", "audio"),
        ("notify_", "notify"),
        ("automation_", "automation"),
    )

    _GROUP_ALIASES: dict[str, str] = {
        "zen": "zen",
        "browser": "browser",
        "gui": "gui",
        "git": "git",
        "web": "web",
        "webfetch": "web",
        "lsp": "lsp",
        "audio": "audio",
        "notify": "notify",
        "automation": "automation",
    }

    _REQUEST_PHRASE_RE: re.Pattern[str] = re.compile(
        r"\b(don'?t have|do not have|missing|no\s+\w*\s*tools?|"
        r"need\s+(?:\w+\s+){0,2}tools?|request(?:ing)?|unavailable|"
        r"not available|not provided|enable|unlock|cannot access|"
        r"can'?t access|unable to)\b",
        re.IGNORECASE,
    )

    def _group_for_tool_name(self, name: str) -> str | None:
        """Resolve a tool or alias/prefix name to its registry group."""
        spec = self.registry.get(name)
        if spec is not None:
            return spec.group
        low = (name or "").strip().lower()
        if not low:
            return None
        if low in self._GROUP_ALIASES:
            return self._GROUP_ALIASES[low]
        for prefix, group in self._PREFIX_GROUPS:
            if low.startswith(prefix):
                return group
        return None

    def _optional_tool_map(self) -> dict[str, str]:
        """Map non-core registered tool names and aliases to their group."""
        mapping: dict[str, str] = {}
        for spec in self.registry.specs():
            if spec.group == "core":
                continue
            mapping[spec.name.lower()] = spec.group
            for alias in spec.aliases:
                mapping[alias.lower()] = spec.group
        return mapping

    def _detect_requested_groups(
        self,
        text: str,
        reasoning: str,
        active_groups: set[str],
        *,
        step: int,
    ) -> set[str]:
        """Detect filtered-out tool groups requested by the model when it omits tool_calls."""
        combined = f"{text}\n{reasoning}".strip()
        if not combined:
            return set()
        found: set[str] = set()
        tokens = set(re.findall(r"[a-z0-9_]+", combined.lower()))
        has_request_phrase = bool(self._REQUEST_PHRASE_RE.search(combined))

        # Exact filtered-out tool names mentioned on step 1 or with request wording.
        if step == 1 or has_request_phrase:
            for tool_name, group in self._optional_tool_map().items():
                if group not in active_groups and tool_name in tokens:
                    found.add(group)

        # Group/capability requests (e.g. "I don't have browser/zen tools").
        if has_request_phrase:
            for group, pattern in self._GROUP_PATTERNS:
                if group not in active_groups and pattern.search(combined):
                    found.add(group)
        return found - active_groups

    def _select_tool_groups(
        self,
        conversation: list[dict[str, Any]],
        *,
        extra_groups: set[str] | None = None,
    ) -> set[str]:
        """Always send core/skills/mcp; unlock optional groups when conversation needs them."""
        groups: set[str] = {"core", "skills", "mcp"}
        if extra_groups:
            groups.update(extra_groups)
        parts: list[str] = []
        used_tools: set[str] = set()
        for message in conversation:
            role = message.get("role")
            if role not in ("user", "assistant", "tool"):
                continue
            content = message.get("content")
            if isinstance(content, str):
                parts.append(content)
            elif isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        parts.append(str(item.get("text") or ""))
                    elif isinstance(item, dict) and item.get("type") == "image_url":
                        groups.add("gui")
            for call in message.get("tool_calls") or []:
                fn = (call.get("function") or {}).get("name")
                if fn:
                    used_tools.add(str(fn))
            if role == "tool" and message.get("name"):
                used_tools.add(str(message["name"]))

        for name in used_tools:
            group = self._group_for_tool_name(name)
            if group is not None:
                groups.add(group)

        text = "\n".join(parts)
        for group, pattern in self._GROUP_PATTERNS:
            if pattern.search(text):
                groups.add(group)
        if text:
            tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
            for tool_name, group in self._optional_tool_map().items():
                if group not in groups and tool_name in tokens:
                    groups.add(group)
        return groups

    def _tools_for_step(
        self,
        conversation: list[dict[str, Any]],
        *,
        extra_groups: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        return self.registry.openai_tools(
            groups=self._select_tool_groups(conversation, extra_groups=extra_groups)
        )

    # ── Conversation preparation ────────────────────────────────────────

    def _prepare(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        prepared: list[dict[str, Any]] = []
        checkpoints: list[dict[str, Any]] = []
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content")
            if content is None:
                content = ""
            if role == "system":
                if "<conversation-checkpoint>" in str(content):
                    checkpoints.append({"role": "system", "content": str(content)})
                continue
            if role not in ("user", "assistant", "tool"):
                continue
            cleaned: dict[str, Any] = {
                "role": role,
                "content": content if isinstance(content, list) else str(content),
            }
            if role == "assistant" and message.get("tool_calls"):
                cleaned["tool_calls"] = message["tool_calls"]
            if role == "tool":
                cleaned["tool_call_id"] = message.get("tool_call_id") or ""
                cleaned["name"] = message.get("name") or "tool"
            prepared.append(cleaned)
        return [{"role": "system", "content": self.system_prompt}, *checkpoints, *prepared]

    # ── Streaming one provider step ─────────────────────────────────────

    async def _stream_step(
        self,
        conversation: list[dict[str, Any]],
        state: dict[str, Any],
        *,
        unlocked_groups: set[str] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        tools = self._tools_for_step(conversation, extra_groups=unlocked_groups)
        max_tokens = max(1, int(getattr(self.settings, "agent_max_tokens", 4096)))
        retrying = False

        while True:
            state["_round_trips"] = int(state.get("_round_trips", 0)) + 1
            # Buffer tool-call events until the step ends: if the model ran
            # out of tokens in the middle of a JSON argument string, the
            # parsed call is broken and must be re-generated, not executed.
            tool_events: list[Any] = []
            async for event in self.provider.stream(
                conversation,
                tools,
                temperature=getattr(self, "sampling", {}).get(
                    "temperature", getattr(self.settings, "temperature", 0.7)
                ),
                max_tokens=max_tokens,
                top_p=getattr(self, "sampling", {}).get("top_p"),
                repeat_penalty=getattr(self, "sampling", {}).get("repeat_penalty"),
            ):
                if event.type in ("tool_calls", "usage", "done"):
                    tool_events.append(event)
                    continue
                if retrying:
                    # Text from the first attempt was already shown; never
                    # duplicate it when retrying just to recover a tool call.
                    continue
                if event.type == "text":
                    state["text"].append(event.text)
                    yield AgentEvent("text", event.text)
                elif event.type == "text_replace":
                    # Tool-call XML arrived as text; keep only the real prose.
                    state["text"] = [event.text] if event.text else []
                    yield AgentEvent("text_replace", event.text)
                elif event.type == "reasoning":
                    state["reasoning"].append(event.text)
                    yield AgentEvent("reasoning", event.text)

            broken = any(
                event.type == "tool_calls"
                and any(
                    call.error and "Could not parse tool arguments" in call.error
                    for call in event.tool_calls
                )
                for event in tool_events
            )
            if broken and max_tokens < 8192:
                max_tokens = min(8192, max_tokens * 2)
                retrying = True
                runlog.log(
                    {
                        "type": "tool_call_retry",
                        "reason": "truncated JSON arguments",
                        "max_tokens": max_tokens,
                    }
                )
                continue

            for event in tool_events:
                if event.type == "tool_calls":
                    state["tool_calls"] = event.tool_calls
                elif event.type == "usage":
                    state["usage"].update(event.usage)
                    completion = event.usage.get("output_tokens")
                    if isinstance(completion, int):
                        state["gen_tokens_total"] += completion
                    gen_ms = event.usage.get("gen_ms")
                    if isinstance(gen_ms, (int, float)):
                        state["gen_ms_total"] += float(gen_ms)
                    # Cumulative across tool steps: one stats line for the whole
                    # turn, computed from the same generation counters everywhere.
                    yield AgentEvent(
                        "usage",
                        {
                            **event.usage,
                            "output_tokens": state["gen_tokens_total"],
                            "gen_ms": round(state["gen_ms_total"], 1),
                            # Real prompt_n from llama.cpp for this step,
                            # including tool outputs; the UI shows ctx usage.
                            "prompt_tokens": state["usage"].get("input_tokens", 0),
                        },
                    )
                elif event.type == "done":
                    state["finish_reason"] = event.finish_reason
                    yield AgentEvent("done", event.finish_reason)
            break

    async def _continue_answer(
        self,
        conversation: list[dict[str, Any]],
        partial: str,
    ) -> str:
        """One extra no-tools call when the model hit the token limit."""
        parts: list[str] = []
        try:
            async for event in self.provider.stream(
                [*conversation, {"role": "assistant", "content": partial}],
                [],
                temperature=getattr(self.settings, "temperature", 0.7),
                max_tokens=SEARCH_ANSWER_MAX_TOKENS,
            ):
                if event.type == "text":
                    parts.append(event.text)
        except Exception:  # noqa: BLE001 - never fail the turn over a continuation
            pass
        continuation = "".join(parts).strip()
        runlog.log(
            {
                "type": "continuation",
                "reason": "finish_reason=length",
                "partial_chars": len(partial),
                "continued_chars": len(continuation),
            }
        )
        return continuation

    # ── Prompt cache warmup ─────────────────────────────────────────────

    async def warmup(self) -> bool:
        """Prime the model's prompt cache with this agent's exact prefix.

        On CPU-only servers processing the system prompt and tool schemas can
        take a minute. Doing it once ahead of time keeps the first real step
        fast, and the cached prefix is reused by every later step.
        """
        warmup = getattr(self.provider, "warmup", None)
        if warmup is None:
            return False
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": "Warm up the prompt cache."},
        ]
        try:
            return bool(await warmup(messages, self.registry.openai_tools()))
        except Exception:  # noqa: BLE001 - warmup must never break a run
            return False

    # ── Main loop ───────────────────────────────────────────────────────

    @staticmethod
    def _screen_message_kind(message: dict[str, Any]) -> str | None:
        if message.get("role") != "user":
            return None
        content = message.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict) and first.get("type") == "text":
                text = str(first.get("text") or "")
                if text in ("[live screen keyframe]", "[screen after action]"):
                    return "image"
        elif isinstance(content, str) and content.startswith("[screen after action — OCR]"):
            return "ocr"
        return None

    @classmethod
    def _prune_screen_frames(
        cls, conversation: list[dict[str, Any]], *, keep: int = 1
    ) -> None:
        """Keep only the latest ``keep`` screen frames/OCR snapshots in context."""
        kept_img = 0
        kept_ocr = 0
        drop_indices: set[int] = set()
        for idx in range(len(conversation) - 1, -1, -1):
            kind = cls._screen_message_kind(conversation[idx])
            if kind == "image":
                if kept_img < keep:
                    kept_img += 1
                else:
                    drop_indices.add(idx)
            elif kind == "ocr":
                if kept_ocr < keep:
                    kept_ocr += 1
                else:
                    drop_indices.add(idx)
        if drop_indices:
            conversation[:] = [
                msg for idx, msg in enumerate(conversation) if idx not in drop_indices
            ]

    async def _attach_live_screen(self, conversation: list[dict[str, Any]]) -> None:
        """Add at most one fresh keyframe before a model step when vision is active."""
        watcher = getattr(self, "screen_watcher", None)
        if watcher is None or not watcher.active or not getattr(self, "vision", True):
            return
        frames = await watcher.latest(1)
        fresh = [frame for frame in frames if frame.captured > self._last_frame_captured]
        if not fresh:
            return
        self._last_frame_captured = fresh[0].captured
        parts: list[dict[str, Any]] = [
            {"type": "text", "text": "[live screen keyframe]"},
            {"type": "image_url", "image_url": {"url": fresh[0].data_uri()}},
        ]
        conversation.append({"role": "user", "content": parts})
        self._prune_screen_frames(conversation, keep=1)

    def _attach_tool_frame(
        self, conversation: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> None:
        """Forward the post-action frame/OCR attached by the tool registry."""
        attached = False
        for message in messages:
            image = (message.get("metadata") or {}).get("screen_frame")
            if image and getattr(self, "vision", True):
                conversation.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "[screen after action]"},
                            {"type": "image_url", "image_url": {"url": image}},
                        ],
                    }
                )
                attached = True
            text = (message.get("metadata") or {}).get("screen_ocr")
            if text:
                conversation.append(
                    {"role": "user", "content": f"[screen after action — OCR]\n{text[:2000]}"}
                )
                attached = True
        if attached:
            self._prune_screen_frames(conversation, keep=1)

    async def run(
        self,
        messages: list[dict[str, Any]],
    ) -> AsyncIterator[AgentEvent]:
        conversation = self._prepare(messages)
        step = 0
        empty_retries = 0
        group_retries = 0
        completion_retries = 0
        verification_retries = 0
        unlocked_groups: set[str] = set()
        unresolved: list[dict[str, Any]] = []
        last_mutation_step = 0
        last_verification_step = 0
        last_verification: dict[str, Any] | None = None
        last_call_signature = ""
        repeat_count = 0
        loop_stopped = False
        stop_reason = ""
        signature_history: list[str] = []
        nudged_signatures: set[str] = set()
        mutation_seen = False
        idle_steps = 0
        idle_nudged = False
        empty_search_streak = 0
        search_nudged = False
        # Latency audit for this turn.
        turn_started = time.monotonic()
        first_token_at: float | None = None
        tool_ms = 0.0
        tool_count = 0
        finish_label = "complete"
        turn_gen_tokens = 0
        turn_gen_ms = 0.0
        round_trips = 0

        # Latency audit helper: one record per turn, whatever the exit path.
        def log_turn(outcome: str) -> None:
            total_ms = round((time.monotonic() - turn_started) * 1000, 1)
            ttft_ms = (
                round((first_token_at - turn_started) * 1000, 1) if first_token_at else None
            )
            record: dict[str, Any] = {
                "type": "turn",
                "outcome": outcome,
                "steps": step,
                "total_ms": total_ms,
                "ttft_ms": ttft_ms,
                "tool_ms": round(tool_ms, 1),
                "tool_calls": tool_count,
                "stop_reason": stop_reason,
            }
            if runlog.timing_enabled():
                record.update({"run_id": self.task_id, "round_trips": round_trips})
            runlog.log(record)

        def has_budget(current: int) -> bool:
            return self.max_steps == 0 or current < self.max_steps

        while has_budget(step):
            step += 1
            yield AgentEvent("step_start", {"step": step, "max_steps": self.max_steps})
            await self._attach_live_screen(conversation)
            step_groups = self._select_tool_groups(
                conversation, extra_groups=unlocked_groups
            )

            # Compact before the call when the window is getting full.
            if self.compactor is not None:
                try:
                    extra = len(
                        json.dumps(
                            self._tools_for_step(
                                conversation, extra_groups=unlocked_groups
                            )
                        )
                    )
                    if self.compactor.should_compact(conversation, extra_chars=extra):
                        result = await self.compactor.compact(conversation, reason="auto")
                        if result is not None:
                            conversation = result.messages
                            self._persist_checkpoint(result.summary, result.reason)
                            yield AgentEvent(
                                "compaction",
                                {
                                    "reason": result.reason,
                                    "removed": result.removed,
                                    "before_tokens": result.before_tokens,
                                    "after_tokens": result.after_tokens,
                                },
                            )
                except Exception as exc:  # noqa: BLE001 - compaction must not kill the run
                    yield AgentEvent("compaction_error", str(exc))

            state: dict[str, Any] = {
                "text": [],
                "reasoning": [],
                "tool_calls": [],
                "usage": {},
                "finish_reason": "",
                "gen_tokens_total": turn_gen_tokens,
                "gen_ms_total": turn_gen_ms,
                "_round_trips": 0,
            }

            overflow_retry = False
            while True:
                try:
                    async for event in self._stream_step(
                        conversation, state, unlocked_groups=unlocked_groups
                    ):
                        if event.type in ("text", "reasoning") and first_token_at is None:
                            first_token_at = time.monotonic()
                        yield event
                    break
                except ContextOverflowError:
                    if overflow_retry or self.compactor is None:
                        yield AgentEvent(
                            "error",
                            "Context overflow: the conversation is too large for the "
                            "server's window and could not be compacted. Run /compact "
                            "or start a new chat to continue.",
                        )
                        log_turn("context_overflow")
                        return
                    overflow_retry = True
                    result = await self.compactor.compact(conversation, reason="overflow")
                    if result is None:
                        yield AgentEvent(
                            "error",
                            "Context overflow: there were no older turns left to compact. "
                            "Run /compact or start a new chat to continue.",
                        )
                        return
                    conversation = result.messages
                    self._persist_checkpoint(result.summary, "overflow")
                    yield AgentEvent(
                        "compaction",
                        {
                            "reason": "overflow",
                            "removed": result.removed,
                            "before_tokens": result.before_tokens,
                            "after_tokens": result.after_tokens,
                        },
                    )
                    state = {
                        "text": [],
                        "reasoning": [],
                        "tool_calls": [],
                        "usage": {},
                        "finish_reason": "",
                        "gen_tokens_total": turn_gen_tokens,
                        "gen_ms_total": turn_gen_ms,
                    }
                except NativeToolsUnsupported as exc:
                    yield AgentEvent(
                        "error",
                        f"Native tool calling is not supported by this server/model: {exc}",
                    )
                    log_turn("tools_unsupported")
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    yield AgentEvent("error", f"Model stream error: {type(exc).__name__}: {exc}")
                    log_turn("stream_error")
                    return

            # Carry generation totals into the next tool step so the final
            # usage event (and therefore both tok/s displays) covers the
            # whole turn, not just the last provider call.
            turn_gen_tokens = state["gen_tokens_total"]
            turn_gen_ms = state["gen_ms_total"]
            round_trips += int(state.get("_round_trips", 0))

            raw_text = "".join(state["text"])
            leaked_tool_tokens = bool(not state["tool_calls"] and self._LEAKED_TOOL_RE.search(raw_text))

            if state["finish_reason"] == "length" and not state["tool_calls"] and not state.get("continued") and not leaked_tool_tokens:
                partial = raw_text.strip()
                if partial:
                    state["continued"] = True
                    continuation = await self._continue_answer(conversation, partial)
                    if continuation:
                        state["text"].append(continuation)
                        yield AgentEvent("text", continuation)
                        state["finish_reason"] = "stop"

            text = "".join(state["text"])
            if leaked_tool_tokens:
                text = self._LEAKED_TOOL_RE.sub("", text).strip()
            reasoning = "".join(state["reasoning"])
            tool_calls: list[ToolCall] = state["tool_calls"] or []
            # Some NIM reasoning models emit reasoning but no final text. Use it
            # as the answer rather than ending the turn with "no final answer".
            if not text.strip() and not tool_calls and not leaked_tool_tokens and reasoning.strip():
                text = reasoning.strip()
            if reasoning:
                yield AgentEvent("reasoning_done", reasoning)
            yield AgentEvent(
                "provider",
                {"name": self.provider.last_provider, "finish_reason": state["finish_reason"]},
            )

            if not tool_calls:
                if leaked_tool_tokens and empty_retries < 1:
                    empty_retries += 1
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                "Your previous response leaked raw <|tool_call|> text tokens instead of calling a tool. "
                                "Use the native tool_calls API (the shell tool is named 'bash', never 'shell') and do not emit <|tool_call|> tokens as text."
                            ),
                        }
                    )
                    continue

                if not text.strip() and empty_retries < 1:
                    empty_retries += 1
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                "Your previous response was empty. Continue the task. "
                                "Call a tool or provide a final answer."
                            ),
                        }
                    )
                    continue

                requested_groups = self._detect_requested_groups(
                    text, reasoning, step_groups, step=step
                )
                if requested_groups and group_retries < 2 and has_budget(step):
                    group_retries += 1
                    unlocked_groups.update(requested_groups)
                    if text.strip():
                        conversation.append({"role": "assistant", "content": text})
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                f"Unlocked tool groups: {', '.join(sorted(requested_groups))}. "
                                "Continue and call the appropriate tool."
                            ),
                        }
                    )
                    yield AgentEvent("tool_group_unlocked", sorted(requested_groups))
                    continue

                needs_correction = bool(unresolved) and (
                    not text.strip()
                    or self._claims_success(text)
                    or not self._acknowledges_failure(text)
                )
                if (
                    needs_correction
                    and completion_retries < 1
                    and has_budget(step)
                ):
                    completion_retries += 1
                    conversation.append(
                        {"role": "user", "content": self._completion_nudge(unresolved)}
                    )
                    yield AgentEvent(
                        "completion_warning",
                        {"reason": "unresolved_failures", "failures": unresolved},
                    )
                    continue

                stale_verification = (
                    last_mutation_step > last_verification_step > 0
                    and last_verification is not None
                    and last_verification.get("tool") == "bash"
                )
                needs_verification = stale_verification and (
                    self._claims_success(text)
                    or not self._acknowledges_failure(text)
                )
                if (
                    needs_verification
                    and verification_retries < 1
                    and has_budget(step)
                ):
                    verification_retries += 1
                    conversation.append(
                        {
                            "role": "user",
                            "content": self._verification_nudge(last_verification),
                        }
                    )
                    yield AgentEvent(
                        "completion_warning",
                        {
                            "reason": "stale_verification",
                            "last_mutation_step": last_mutation_step,
                            "last_verification_step": last_verification_step,
                        },
                    )
                    continue

                if not text.strip():
                    last_tool = next(
                        (
                            str(message.get("content") or "")
                            for message in reversed(conversation)
                            if message.get("role") == "tool"
                        ),
                        "",
                    )
                    text = self._incomplete_summary(unresolved, last_tool[:300])
                elif unresolved and (
                    not self._acknowledges_failure(text)
                    or self._claims_success(text)
                ):
                    text = self._annotate_incomplete(text, unresolved)
                    yield AgentEvent(
                        "completion_warning",
                        {"reason": "annotated_completion", "failures": unresolved},
                    )
                elif stale_verification and (
                    self._claims_success(text)
                    or not self._acknowledges_failure(text)
                ):
                    text = self._annotate_stale(text)
                    yield AgentEvent(
                        "completion_warning", {"reason": "annotated_stale_verification"}
                    )

                conversation.append({"role": "assistant", "content": text})
                self._persist_message("assistant", text)
                yield AgentEvent("assistant_message", {"role": "assistant", "content": text})
                yield AgentEvent("complete", text)
                log_turn("complete")
                return

            # Normalize IDs so every call is addressable.
            for index, call in enumerate(tool_calls):
                if not call.id:
                    call.id = f"call_{step}_{index}"

            assistant_message = self._assistant_tool_message(text, tool_calls)
            conversation.append(assistant_message)
            self._persist_message(
                "assistant",
                text,
                metadata={"tool_calls": assistant_message["tool_calls"]},
            )
            yield AgentEvent("assistant_message", assistant_message)

            signature = "|".join(
                f"{call.name}:{json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)}"
                for call in tool_calls
            )
            # Look at a short window, not just consecutive steps: models often
            # alternate between two calls (ls, test, ls, test) and never repeat
            # the same one twice in a row.
            signature_history.append(signature)
            if len(signature_history) > 6:
                signature_history.pop(0)
            repeat_count = signature_history.count(signature)
            last_call_signature = signature

            results: dict[int, ToolResult] = {}
            try:
                async for event in self._execute_calls(tool_calls, step, results):
                    yield event
            except BaseException:
                # The assistant tool-call message is already persisted. Without
                # matching tool messages the next provider call is invalid, so
                # close the loop before propagating cancellation/errors.
                self._persist_interrupted_tool_results(tool_calls, results)
                raise
            ordered: list[tuple[ToolCall, ToolResult]] = []
            step_mutated = False
            for index, call in enumerate(tool_calls):
                result = results.get(index) or ToolResult.failure(
                    "Tool did not return a result (cancelled or timed out)."
                )
                exec_ms = result.metadata.get("exec_ms")
                if isinstance(exec_ms, (int, float)):
                    tool_ms += float(exec_ms)
                    tool_count += 1
                call_group = self._group_for_tool_name(call.name)
                if call_group and call_group not in step_groups:
                    unlocked_groups.add(call_group)
                if not result.metadata.get("group_unlocked"):
                    self._track_failure(unresolved, call, result)
                if call.name == "web_search":
                    empty_search_streak = (
                        empty_search_streak + 1
                        if "No reliable results" in result.output
                        else 0
                    )
                if result.ok:
                    if self._is_mutating_call(call, result):
                        step_mutated = True
                    if call.name in _MUTATING_TOOLS:
                        # A no-op write did not change the verified state.
                        if call.name != "write" or result.metadata.get("changed", True):
                            last_mutation_step = step
                    elif call.name in _VERIFYING_TOOLS:
                        last_verification_step = step
                        last_verification = {
                            "tool": call.name,
                            "args": call.arguments,
                            "output": result.output,
                            "step": step,
                        }
                ordered.append((call, result))
                context_output = result.output[: CONTEXT_TOOL_OUTPUT_TOKENS * 4]
                if len(context_output) < len(result.output):
                    context_output += "\n... [tool output truncated for context; full output is in the UI]"
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "name": call.name,
                    "content": context_output,
                }
                conversation.append(tool_message)
                self._attach_tool_frame(conversation, [{"metadata": result.metadata}])
                self._persist_message(
                    "tool",
                    context_output,
                    tool_call_id=call.id,
                    name=call.name,
                    metadata={
                        "ok": result.ok, "tool_name": call.name,
                        "context_chars": len(context_output),
                        "full_chars": len(result.output),
                    },
                )
                yield AgentEvent("tool_message", tool_message)

            if step_mutated:
                mutation_seen = True
                idle_steps = 0
                idle_nudged = False
            elif mutation_seen:
                idle_steps += 1

            if empty_search_streak >= 2 and not search_nudged:
                search_nudged = True
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            "Web search returned no results twice. Answer directly "
                            "from what you know; do not call web_search again."
                        ),
                    }
                )
                yield AgentEvent("loop_warning", {"reason": "empty_web_search"})

            if repeat_count >= 3 and signature not in nudged_signatures:
                nudged_signatures.add(signature)
                warning = (
                    "You have called the same tool(s) with identical arguments "
                    f"{repeat_count} times in the last few steps. The result will not "
                    "change. Use a different approach or give your final answer now."
                )
                conversation.append({"role": "user", "content": warning})
                yield AgentEvent(
                    "loop_warning",
                    {"repeat_count": repeat_count, "signature": signature},
                )
            if repeat_count >= 4 or (
                len(signature_history) >= 6 and len(set(signature_history)) <= 2
            ):
                loop_stopped = True
                stop_reason = (
                    "Stopped because the same few tool calls were repeated without "
                    "making progress."
                )
                break

            # After a successful change, a model that only reads for several
            # steps in a row is usually re-checking work that is already done.
            if mutation_seen and idle_steps >= 3 and not idle_nudged and not unresolved:
                idle_nudged = True
                conversation.append(
                    {"role": "user", "content": self._idle_nudge(idle_steps)}
                )
                yield AgentEvent(
                    "loop_warning",
                    {"reason": "redundant_verification", "idle_steps": idle_steps},
                )
            if mutation_seen and idle_steps >= 5 and not unresolved:
                loop_stopped = True
                stop_reason = (
                    "Stopped because the requested change was already applied and "
                    f"the last {idle_steps} steps only re-read the result."
                )
                break

        # Ask for a final summary without tools when a cap exists or a guard fired.
        final = await self._finalize(conversation)
        if final:
            self._persist_message("assistant", final)
            yield AgentEvent("complete", final)
        elif loop_stopped:
            yield AgentEvent(
                "complete",
                f"{stop_reason} Review the tool output above and give the agent a "
                "more specific instruction.",
            )
        else:
            yield AgentEvent(
                "complete",
                f"Reached the {self.max_steps}-step limit. Review the tool output above for progress.",
            )
        log_turn("step_limit" if not loop_stopped else "loop_stopped")

    # ── Tool execution ──────────────────────────────────────────────────

    @staticmethod
    def _assistant_tool_message(text: str, calls: list[ToolCall]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": text,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
                for call in calls
            ],
        }

    @staticmethod
    def _call_key(call: ToolCall) -> tuple[str, str]:
        """Stable identity for resolving a failure with a later success."""
        args = call.arguments or {}
        if call.name == "bash":
            command = args.get("command") or args.get("cmd") or ""
            return ("bash", str(command).strip())
        for key in ("path", "file_path", "file", "workdir", "cwd", "pattern"):
            value = args.get(key)
            if value:
                return ("fs", str(value).strip().lstrip("./") or ".")
        try:
            return (call.name, json.dumps(args, sort_keys=True, ensure_ascii=False))
        except Exception:
            return (call.name, str(args))

    @staticmethod
    def _bash_shape(command: str) -> tuple[str, set[str]]:
        """Return ``(verb, targets)`` for a shell command.

        ``rm snake`` and ``rm -r snake`` share the verb ``rm`` and the target
        ``snake``, which lets a corrected command clear the earlier failure.
        """
        tokens = [tok for tok in re.split(r"[\s'\"|;&()]+", command or "") if tok]
        verb = ""
        targets: set[str] = set()
        for token in tokens:
            if token.startswith("-"):
                continue
            if not verb:
                verb = _SHELL_VERB_ALIASES.get(token, token)
                continue
            cleaned = token.strip("'\"`").rstrip("/")
            if cleaned and not cleaned.isdigit():
                targets.add(cleaned.lstrip("./") or ".")
        return verb, targets

    @classmethod
    def _resolves_bash_failure(
        cls, item: dict[str, Any], verb: str, targets: set[str]
    ) -> bool:
        """Did this successful command fix the earlier failed one?"""
        if item.get("tool") != "bash" or not verb or not targets:
            return False
        args = item.get("args") or {}
        failed_verb, failed_targets = cls._bash_shape(str(args.get("command") or ""))
        if failed_verb != verb:
            return False
        return bool(failed_targets & targets)

    @classmethod
    def _is_mutating_call(cls, call: ToolCall, result: ToolResult) -> bool:
        """Did this call change the workspace?"""
        if not result.ok:
            return False
        if call.name in _MUTATING_TOOLS:
            return call.name != "write" or result.metadata.get("changed", True)
        if call.name == "bash":
            verb, targets = cls._bash_shape(str(call.arguments.get("command") or ""))
            if verb in _MUTATING_SHELL_VERBS:
                return True
            return bool(targets & _MUTATING_SUBCOMMANDS)
        return False

    @staticmethod
    def _is_blocking_failure(call: ToolCall, result: ToolResult) -> bool:
        if result.ok:
            return False
        text = f"{result.output}\n{result.error or ''}".lower()
        if any(marker in text for marker in _BLOCKING_FAILURE_MARKERS):
            return True
        exit_code = (result.metadata or {}).get("exit_code")
        if exit_code not in (None, 0):
            return True
        # Mutating/terminal tools that reject their arguments did not perform
        # the requested operation, so their failure is blocking.
        return call.name in {"write", "edit", "patch", "bash"}

    @classmethod
    def _track_failure(
        cls,
        unresolved: list[dict[str, Any]],
        call: ToolCall,
        result: ToolResult,
    ) -> None:
        key = cls._call_key(call)
        if result.ok:
            unresolved[:] = [item for item in unresolved if item["key"] != key]
            # A corrected command is a different string ("rm x" vs "rm -r x"),
            # so also clear earlier failures of the same operation on the same
            # target. Otherwise a fixed mistake still looks unresolved.
            if call.name == "bash":
                verb, targets = cls._bash_shape(
                    str(call.arguments.get("command") or "")
                )
                if verb and targets:
                    unresolved[:] = [
                        item
                        for item in unresolved
                        if not cls._resolves_bash_failure(item, verb, targets)
                    ]
            return
        if not cls._is_blocking_failure(call, result):
            return
        unresolved[:] = [item for item in unresolved if item["key"] != key]
        unresolved.append(
            {
                "key": key,
                "tool": call.name,
                "args": call.arguments,
                "output": result.output,
            }
        )

    @staticmethod
    def _failure_lines(unresolved: list[dict[str, Any]], limit: int = 5) -> list[str]:
        lines: list[str] = []
        for item in unresolved[-limit:]:
            detail = " ".join(str(item.get("output") or "").split())
            if len(detail) > 240:
                detail = detail[:237] + "..."
            lines.append(f"- {item['tool']}: {detail}")
        return lines

    @classmethod
    def _completion_nudge(cls, unresolved: list[dict[str, Any]]) -> str:
        return (
            "Some tool calls failed and were not resolved:\n"
            + "\n".join(cls._failure_lines(unresolved))
            + "\n\nDo not claim the task is complete. Either fix the failure with a "
            "different approach, or tell the user clearly that the task could not be "
            "completed and explain why. If access was denied by the workspace or OS "
            "permissions, say what the user must change."
        )

    @classmethod
    def _incomplete_summary(
        cls, unresolved: list[dict[str, Any]], last_output: str = ""
    ) -> str:
        if not unresolved:
            evidence = last_output.strip().replace("\n", " ")[:220]
            if evidence:
                return f"Done. Last result: {evidence}"
            return "The task ran but I could not confirm a final result."
        return (
            "I could not confirm that the task completed. These tool calls failed:\n"
            + "\n".join(cls._failure_lines(unresolved))
            + "\n\nThe task may be incomplete."
        )

    @classmethod
    def _annotate_incomplete(cls, text: str, unresolved: list[dict[str, Any]]) -> str:
        note = (
            "⚠️ Completion not verified. These tool calls failed and were not "
            "resolved:\n"
            + "\n".join(cls._failure_lines(unresolved))
        )
        return f"{note}\n\n{text}".strip()

    @classmethod
    def _verification_nudge(cls, verification: dict[str, Any] | None) -> str:
        lines = [
            "You changed files after your last successful verification."
        ]
        if verification:
            args = verification.get("args") or {}
            detail = args.get("command") if verification.get("tool") == "bash" else None
            if detail:
                lines.append(f"Your last successful check was: `{detail}`")
            output = " ".join(str(verification.get("output") or "").split())
            if output:
                if len(output) > 300:
                    output = output[:297] + "..."
                lines.append(f"It produced: {output}")
        lines.append(
            "Re-run that check now and report the actual result before claiming "
            "the task is complete. If it fails, fix it or tell the user that the "
            "task is not complete."
        )
        return "\n\n".join(lines)

    @staticmethod
    def _annotate_stale(text: str) -> str:
        return (
            "⚠️ Completion not verified: files were changed after the last "
            "successful check. Re-run the relevant test before trusting this "
            "result.\n\n"
            f"{text}"
        ).strip()

    @staticmethod
    def _idle_nudge(idle_steps: int) -> str:
        return (
            f"The requested change was already applied and the last {idle_steps} "
            "steps only re-read the result without changing anything. If the tool "
            "output already shows the goal was reached, stop calling tools and "
            "give your final answer now. Only keep going if something is still "
            "actually broken."
        )

    @staticmethod
    def _acknowledges_failure(text: str) -> bool:
        return bool(_FAILURE_ACK.search(text))

    @staticmethod
    def _claims_success(text: str) -> bool:
        for match in _SUCCESS_CLAIM.finditer(text):
            # Only an immediately preceding negation ("not completed",
            # "couldn't finish") cancels the claim. A distant "no" in another
            # sentence must not hide a real completion claim.
            prefix = text[max(0, match.start() - 24) : match.start()]
            if not _NEGATION_BEFORE.search(prefix):
                return True
        return False

    def _permission_resources(self, spec: ToolSpec, args: dict[str, Any]) -> list[str]:
        if spec.permission == "bash":
            command = args.get("command") or args.get("cmd") or ""
            return [str(command)]
        if spec.permission in ("read", "edit"):
            paths: list[str] = []
            for key in ("path", "file_path", "file", "workdir", "cwd"):
                value = args.get(key)
                if value:
                    paths.append(str(value).lstrip("./") or ".")
            patch_text = args.get("patch_text") or args.get("patch")
            if isinstance(patch_text, str):
                for match in re.finditer(
                    r"\*\*\* (?:Add|Update|Delete) File:\s*(.+)", patch_text
                ):
                    paths.append(match.group(1).strip().lstrip("./"))
                for match in re.finditer(r"\*\*\* Move to:\s*(.+)", patch_text):
                    paths.append(match.group(1).strip().lstrip("./"))
            return paths or ["*"]
        return ["*"]

    async def _execute_one(
        self,
        index: int,
        call: ToolCall,
        step: int,
        semaphore: asyncio.Semaphore,
    ) -> tuple[int, ToolCall, ToolResult]:
        async with semaphore:
            spec = self.registry.get(call.name)
            if call.error:
                return index, call, ToolResult.failure(call.error)
            if spec is None:
                group = self._group_for_tool_name(call.name)
                if group is not None:
                    unlocked = ToolResult.failure(
                        f"Tool '{call.name}' is not enabled yet; unlocked '{group}' tools for the next step."
                    )
                    unlocked.metadata["group_unlocked"] = group
                    return index, call, unlocked
                available = ", ".join(sorted(self.registry.names()))
                return index, call, ToolResult.failure(
                    f"Unknown tool '{call.name}'. Available tools: {available}"
                )

            resources = self._permission_resources(spec, call.arguments)
            try:
                async with self._permission_lock:
                    await self.permission.authorize(
                        spec.permission,
                        resources,
                        tool=call.name,
                        args=call.arguments,
                    )
            except PermissionDenied as exc:
                return index, call, ToolResult.failure(str(exc))
            except Exception as exc:  # noqa: BLE001
                return index, call, ToolResult.failure(f"Permission check failed: {exc}")

            context = ToolContext(
                root=self.workspace,
                session_id=self.session_id,
                settings=self.settings,
                permission=self.permission,
                extras={
                    "task_id": self.task_id or self.session_id or "default",
                    "vision": self.vision,
                    "screen_watcher": getattr(self, "screen_watcher", None),
                },
            )
            started = time.monotonic()
            try:
                result = await asyncio.wait_for(
                    self.registry.execute(call.name, call.arguments, context),
                    timeout=self.tool_timeout,
                )
            except asyncio.TimeoutError:
                result = ToolResult.failure(
                    f"Tool '{call.name}' timed out after {self.tool_timeout}s"
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                result = ToolResult.failure(f"Tool '{call.name}' failed: {exc}")
            # Latency + exact-output audit: this is byte-for-byte what the
            # model receives as the tool message, so the UI can be checked
            # against the same digest.
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            runlog.log(
                {
                    "type": "tool",
                    "run_id": self.task_id,
                    "name": call.name,
                    "step": step,
                    "ok": result.ok,
                    "ms": elapsed_ms,
                    **runlog.output_for_log(result.output),
                }
            )
            result.metadata.setdefault("exec_ms", elapsed_ms)
            return index, call, result

    async def _execute_calls(
        self,
        calls: list[ToolCall],
        step: int,
        results: dict[int, ToolResult],
    ) -> AsyncIterator[AgentEvent]:
        for call in calls:
            yield AgentEvent(
                "tool_start",
                {
                    "id": call.id,
                    "name": call.name,
                    "args": call.arguments,
                    "step": step,
                },
            )

        semaphore = asyncio.Semaphore(self.parallel_tools)
        tasks = [
            asyncio.create_task(self._execute_one(index, call, step, semaphore))
            for index, call in enumerate(calls)
        ]
        try:
            for completed in asyncio.as_completed(tasks):
                index, call, result = await completed
                results[index] = result
                yield AgentEvent(
                    "tool_finish",
                    {
                        "id": call.id,
                        "name": call.name,
                        "args": call.arguments,
                        "result": result.output,
                        "ok": result.ok,
                        "step": step,
                    },
                )
        except asyncio.CancelledError:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

    # ── Finalization and persistence ────────────────────────────────────

    def _persist_interrupted_tool_results(
        self,
        calls: list[ToolCall],
        results: dict[int, ToolResult],
    ) -> None:
        """Persist a tool message for every call after an interrupted step.

        Completed calls keep their real output; unfinished calls get a failure
        message so the session never contains an assistant tool call without a
        matching tool response.
        """
        if self.store is None or not self.session_id:
            return
        for index, call in enumerate(calls):
            result = results.get(index)
            if result is None:
                output = f"Tool '{call.name}' did not complete (cancelled)."
                ok = False
            else:
                output = result.output
                ok = result.ok
            try:
                self._persist_message(
                    "tool",
                    output,
                    tool_call_id=call.id,
                    name=call.name,
                    metadata={
                        "ok": ok,
                        "tool_name": call.name,
                        "interrupted": result is None,
                    },
                )
            except Exception:
                pass

    async def _finalize(self, conversation: list[dict[str, Any]]) -> str:
        nudge = {
            "role": "user",
            "content": (
                "You have reached the step limit. Do not call any more tools. "
                "Summarize what you completed, what you verified, and what remains."
            ),
        }
        text_parts: list[str] = []
        try:
            async for event in self.provider.stream(
                [*conversation, nudge],
                [],
                temperature=getattr(self.settings, "temperature", 0.7),
                max_tokens=1_200,
            ):
                if event.type == "text":
                    text_parts.append(event.text)
        except Exception:
            return ""
        return "".join(text_parts).strip()

    def _persist_message(
        self,
        role: str,
        content: str,
        *,
        metadata: dict[str, Any] | None = None,
        tool_call_id: str | None = None,
        name: str | None = None,
    ) -> None:
        if self.store is None or not self.session_id:
            return
        try:
            self.store.add_message(
                self.session_id,
                role,
                content,
                metadata=metadata,
                tool_call_id=tool_call_id,
                name=name,
            )
        except Exception:
            pass

    def _persist_checkpoint(self, summary: str, reason: str) -> None:
        if self.store is None or not self.session_id:
            return
        try:
            self.store.add_message(
                self.session_id,
                "system",
                "<conversation-checkpoint>\n" + summary + "\n</conversation-checkpoint>",
                metadata={"kind": "checkpoint", "reason": reason},
            )
            set_summary = getattr(self.store, "set_summary", None)
            if callable(set_summary):
                set_summary(self.session_id, summary)
        except Exception:
            pass

    async def compact_now(self) -> str | None:
        """Force a compaction of the current session and return the summary."""
        if self.compactor is None or self.store is None or not self.session_id:
            return None
        messages = self.store.context_messages(self.session_id)
        result = await self.compactor.compact(self._prepare(messages), reason="manual")
        if result is None:
            return None
        self._persist_checkpoint(result.summary, "manual")
        return result.summary
