"""Shared agent runtime for the HTTP API and terminal clients.

The web server handles every request on its own thread, but MCP and LSP clients
are bound to the asyncio loop that created them. So the agent runs on one
dedicated background loop, and each request gets a thread-safe queue of events
that the SSE handler drains.

Permission prompts travel the same way: the agent emits ``permission_request``
into the run's queue, then awaits a decision that the client posts back to
``/api/permissions/<id>``.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import queue
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from config.settings import Settings
from core.agent import AgentOrchestrator
from core.permissions import PermissionManager, PermissionRequest, PermissionRule, parse_rule
from core.tooling import build_default_registry
from sessions.store import SessionStore
from utils import runlog


@dataclass
class AgentRun:
    """One agent turn: a queue of events plus the ability to cancel it."""

    run_id: str
    session_id: str
    created: float = field(default_factory=time.monotonic)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    events: "queue.Queue[dict[str, Any] | None]" = field(default_factory=queue.Queue)
    future: Any = None
    aborted: bool = False
    sampling: dict[str, float] = field(default_factory=dict)

    def emit(self, payload: dict[str, Any]) -> None:
        self.events.put(payload)

    def close(self) -> None:
        self.events.put(None)


_CURRENT_RUN: contextvars.ContextVar[AgentRun | None] = contextvars.ContextVar(
    "gemma_agent_run", default=None
)


def _json_safe(value: Any) -> Any:
    """Agent payloads are mostly plain data; coerce the rest for SSE."""
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


class AgentRuntime:
    """Owns the agent loop, the cached tool registry and pending approvals."""

    def __init__(self, settings: Settings, store: SessionStore) -> None:
        self.settings = settings
        self.store = store
        try:
            from core.screen.record import purge_stale

            purge_stale()
        except Exception:  # noqa: BLE001 - stale-file cleanup must not block startup
            pass
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._serve_loop, name="spidy-agent", daemon=True)
        self._started = threading.Event()
        self._registry: Any = None
        self._skills: Any = None
        self._mcp: Any = None
        self._lsp: Any = None
        self._mcp_started = False
        self._permissions: dict[str, asyncio.Future[str]] = {}
        self._runs: dict[str, AgentRun] = {}
        self._lock = threading.Lock()
        self._thread.start()
        try:
            from core.voice import voice_input

            voice_input.configure(self.settings)

            def submit_voice(text: str) -> None:
                sessions = self.store.list_sessions()
                if sessions:
                    self.start(sessions[0].id, text)

            voice_input.bind(on_transcript=submit_voice)
            self._loop.call_soon_threadsafe(voice_input.start)
        except Exception:  # noqa: BLE001 - voice input is optional
            pass
        self._started.wait(5)

    # ── loop plumbing ───────────────────────────────────────────────────
    def _serve_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._started.set()
        self._loop.run_forever()

    def close(self) -> None:
        for run in list(self._runs.values()):
            run.aborted = True
            self._cancel(run)
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except RuntimeError:
            pass
        self._thread.join(timeout=5)

    def _submit(self, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _cancel(self, run: AgentRun) -> None:
        future = run.future
        if future is None:
            return
        try:
            self._loop.call_soon_threadsafe(future.cancel)
        except RuntimeError:
            pass

    # ── integrations ────────────────────────────────────────────────────
    async def _ensure_integrations(self) -> Any:
        if self._registry is not None:
            return self._registry

        from core.lsp import LSPManager, lsp_tools
        from core.mcp import MCPManager
        from core.skills import SkillsManager

        registry = build_default_registry()

        if getattr(self.settings, "skills_enabled", True):
            try:
                self._skills = SkillsManager(
                    self.settings.workspace_dir,
                    getattr(self.settings, "skills_dirs", []),
                )
                for spec in self._skills.tool_specs():
                    if registry.get(spec.name) is None:
                        registry.register(spec)
            except Exception:  # noqa: BLE001 - skills are optional
                self._skills = None

        if getattr(self.settings, "lsp_enabled", True):
            try:
                self._lsp = LSPManager(self.settings.workspace_dir)
                for spec in lsp_tools(self._lsp):
                    if registry.get(spec.name) is None:
                        registry.register(spec)
            except Exception:  # noqa: BLE001 - LSP is optional
                self._lsp = None

        if getattr(self.settings, "mcp_enabled", True):
            try:
                self._mcp = MCPManager(
                    self.settings.workspace_dir,
                    getattr(self.settings, "mcp_config", ".spidy/mcp.json"),
                )
                if not self._mcp_started:
                    try:
                        await self._mcp.start()
                    finally:
                        # Never retry a slow connect on every message.
                        self._mcp_started = True
                self._mcp.register_tools(registry)
            except Exception:  # noqa: BLE001 - MCP is optional
                pass

        self._registry = registry
        return registry

    def reload_integrations(self) -> None:
        self._registry = None
        self._mcp_started = False
        if self._skills is not None:
            try:
                self._skills.reload()
            except Exception:  # noqa: BLE001
                pass

    # ── service status (MCP / skills / LSP) ─────────────────────────────

    def service_status(self, service: str) -> str:
        """Sync status snapshot; safe to call from the HTTP thread."""
        if service == "mcp":
            if not getattr(self.settings, "mcp_enabled", True):
                return "MCP is disabled in settings."
            if self._mcp is None:
                return "MCP is not started yet (it starts with the first agent run)."
            return self._mcp.status()
        if service == "skills":
            if not getattr(self.settings, "skills_enabled", True):
                return "Skills are disabled in settings."
            if self._skills is None:
                return "Skills are not loaded yet (they load with the first agent run)."
            return self._skills.summary() or "No skills installed."
        if service == "lsp":
            if not getattr(self.settings, "lsp_enabled", True):
                return "LSP is disabled in settings."
            if self._lsp is None:
                return "LSP is not started yet (it starts with the first agent run)."
            return self._lsp.status()
        return f"Unknown service {service}."

    async def mcp_action(self, action: str) -> str:
        """start|reload|stop, mirroring the classic TUI semantics."""
        if not getattr(self.settings, "mcp_enabled", True):
            return "MCP is disabled in settings."
        if action == "stop":
            if self._mcp is not None:
                await self._mcp.stop()
            self._mcp = None
            self._mcp_started = False
            self._registry = None
            return "MCP stopped."
        from core.mcp import MCPManager

        if self._mcp is None or action == "reload":
            if self._mcp is not None:
                await self._mcp.stop()
            self._mcp = MCPManager(
                self.settings.workspace_dir,
                getattr(self.settings, "mcp_config", ".spidy/mcp.json"),
            )
        if not self._mcp_started or action == "reload":
            try:
                await self._mcp.start()
            except Exception as exc:  # noqa: BLE001 - report, don't crash the loop
                self._mcp_started = True
                return f"MCP start failed: {exc}"
            self._mcp_started = True
            self._registry = None
        return self._mcp.status()

    async def lsp_action(self, action: str) -> str:
        """status|stop."""
        if not getattr(self.settings, "lsp_enabled", True):
            return "LSP is disabled in settings."
        if action == "stop":
            if self._lsp is not None:
                await self._lsp.stop()
            self._lsp = None
            self._registry = None
            return "LSP servers stopped."
        return self.service_status("lsp")

    async def skills_action(self, action: str) -> str:
        """list (status snapshot) | reload."""
        if action == "reload":
            self.reload_integrations()
        return self.service_status("skills")

    # ── permissions ─────────────────────────────────────────────────────
    async def _approve(self, request: PermissionRequest) -> str:
        run = _CURRENT_RUN.get()
        request_id = secrets.token_urlsafe(9)
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        with self._lock:
            self._permissions[request_id] = future
        if run is not None:
            run.emit(
                {
                    "type": "permission_request",
                    "id": request_id,
                    "run_id": run.run_id,
                    "session_id": request.session_id,
                    "action": request.action,
                    "tool": request.tool,
                    "resources": list(request.resources),
                    "summary": request.summary(),
                    "reason": request.reason,
                    "args": _json_safe(request.args),
                }
            )
        try:
            # A generous ceiling: the user may step away mid-run.
            return await asyncio.wait_for(future, timeout=900)
        except asyncio.TimeoutError:
            return "deny"
        finally:
            with self._lock:
                self._permissions.pop(request_id, None)

    def resolve_permission(self, request_id: str, decision: str) -> bool:
        decision = decision if decision in ("allow", "always", "deny") else "deny"
        with self._lock:
            future = self._permissions.get(request_id)
        if future is None:
            return False

        def _set() -> None:
            if not future.done():
                future.set_result(decision)

        try:
            self._loop.call_soon_threadsafe(_set)
        except RuntimeError:
            return False
        return True

    def pending_permissions(self) -> list[str]:
        with self._lock:
            return list(self._permissions)

    # ── runs ────────────────────────────────────────────────────────────
    def _permission_manager(self, session_id: str) -> PermissionManager:
        rules: list[PermissionRule] = []
        for raw in getattr(self.settings, "permission_rules", []) or []:
            try:
                rules.append(parse_rule(raw))
            except ValueError:
                continue
        return PermissionManager(
            mode=getattr(self.settings, "permission_mode", "auto"),
            rules=rules,
            approval=self._approve,
            session_id=session_id,
        )

    def start(
        self,
        session_id: str,
        message: str,
        context: str = "",
        attachments: list[dict[str, Any]] | None = None,
        sampling: dict[str, float] | None = None,
        search_checked: bool = False,
    ) -> AgentRun:
        """Persist the user turn and launch an agent run; drain ``run.events``."""
        if message.strip():
            self.store.add_message(
                session_id,
                "user",
                message,
                metadata={"attachments": attachments or []},
            )
        run = AgentRun(
            run_id=secrets.token_urlsafe(9),
            session_id=session_id,
            attachments=attachments or [],
            sampling=sampling or {},
        )
        with self._lock:
            self._runs[run.run_id] = run
        run.future = self._submit(
            self._execute(run, context, search_checked=search_checked)
        )
        return run

    async def _execute(
        self,
        run: AgentRun,
        context: str = "",
        *,
        search_checked: bool = False,
    ) -> None:
        token = _CURRENT_RUN.set(run)
        entered = time.monotonic()
        runlog.log(
            {
                "type": "stage",
                "stage": "queue",
                "ms": round((entered - run.created) * 1000, 1),
                "run_id": run.run_id,
            }
        )
        try:
            integrations_start = time.monotonic()
            registry = await self._ensure_integrations()
            integrations_ms = (time.monotonic() - integrations_start) * 1000
            runlog.log(
                {
                    "type": "stage",
                    "stage": "integrations",
                    "ms": round(integrations_ms, 1),
                    "run_id": run.run_id,
                }
            )
            messages = self.store.context_messages(run.session_id)
            # Fresh facts must come from the web, never from frozen model memory.
            # The TS client usually supplies this context; force it server-side
            # too so CLI/API callers and skipped research phases get the same data.
            if not search_checked and "Web search results" not in context:
                from core.client import LlamaClient
                from core.orchestrator import decide_search, reset_judge_timeout, take_judge_timeout
                from core.research import reset_timeout_stage, rewrite_query, search_context, take_timeout_stage

                search_started = time.monotonic()
                latest_user = next(
                    (
                        str(item.get("content") or "")
                        for item in reversed(messages)
                        if item.get("role") == "user"
                    ),
                    "",
                )
                if latest_user.strip():
                    try:
                        reset_judge_timeout()
                        reset_timeout_stage()
                        fast_client = LlamaClient(self.settings.with_fast_model())
                        needs, queries = await decide_search(latest_user, fast_client)
                        if not needs and take_judge_timeout():
                            run.emit(
                                {
                                    "type": "search_skipped",
                                    "stage": "judge",
                                    "reason": "timeout",
                                    "message": "search skipped (timeout)",
                                }
                            )
                        if needs:
                            run.emit({"type": "stage", "stage": "searching"})
                            history = [
                                str(item.get("content") or "")[:500]
                                for item in messages
                                if item.get("role") == "user"
                            ][-6:]
                            rewritten = await rewrite_query(
                                queries[0] if queries else latest_user,
                                history,
                                fast_client,
                                self.settings.search_region,
                            )
                            if take_timeout_stage() == "rewrite":
                                run.emit(
                                    {
                                        "type": "search_skipped",
                                        "stage": "rewrite",
                                        "reason": "timeout",
                                        "message": "search skipped (timeout)",
                                    }
                                )
                            candidates = [rewritten] + [
                                query
                                for query in queries + [latest_user]
                                if query != rewritten
                            ]
                            from core.research import _DEEP_READ_TIMEOUT, _SEARCH_TIMEOUT

                            fresh = ""
                            budget = _SEARCH_TIMEOUT + (
                                _DEEP_READ_TIMEOUT
                                if self.settings.searxng_deep_read
                                else 0.0
                            )

                            async def _search_first() -> str:
                                for query in candidates:
                                    hit = await search_context(
                                        query,
                                        searxng_url=self.settings.searxng_url,
                                        deep_read=self.settings.searxng_deep_read,
                                    )
                                    if hit:
                                        return hit
                                return ""

                            try:
                                fresh = await asyncio.wait_for(
                                    _search_first(),
                                    timeout=budget,
                                )
                            except asyncio.TimeoutError:
                                fresh = ""
                                runlog.log(
                                    {
                                        "type": "search_skipped",
                                        "stage": "search",
                                        "reason": "timeout",
                                        "timeout_s": budget,
                                        "run_id": run.run_id,
                                        "query": rewritten,
                                    }
                                )
                                run.emit(
                                    {
                                        "type": "search_skipped",
                                        "stage": "search",
                                        "reason": "timeout",
                                        "message": "search skipped (timeout)",
                                    }
                                )
                            else:
                                inner_stage = take_timeout_stage()
                                if inner_stage:
                                    run.emit(
                                        {
                                            "type": "search_skipped",
                                            "stage": inner_stage,
                                            "reason": "timeout",
                                            "message": "search skipped (timeout)",
                                        }
                                    )
                            if fresh:
                                context = f"{context}\n\n{fresh}".strip()
                                run.emit({"type": "stage", "stage": "reading"})
                                runlog.log(
                                    {
                                        "type": "search_results",
                                        "query": rewritten,
                                        "run_id": run.run_id,
                                        "chars": len(fresh),
                                    }
                                )
                    except Exception as exc:  # noqa: BLE001 - search must not kill a run
                        runlog.log(
                            {
                                "type": "search_error",
                                "run_id": run.run_id,
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                        )
                if runlog.timing_enabled():
                    runlog.log(
                        {
                            "type": "stage",
                            "stage": "in_run_search",
                            "ms": round((time.monotonic() - search_started) * 1000, 1),
                            "run_id": run.run_id,
                        }
                    )

            orchestrator = AgentOrchestrator(
                client=None,
                settings=self.settings,
                max_steps=self.settings.agent_max_steps,
                registry=registry,
                permission=self._permission_manager(run.session_id),
                approval=self._approve,
                store=self.store,
                session_id=run.session_id,
                skills=self._skills,
                provider_mode=getattr(self.settings, "provider", "auto"),
                extra_context=context,
                sampling=run.sampling,
            )
            from core.screen import screen_recorder, screen_watcher

            from core.attachments import multimodal_messages, recent_attachment_messages, vision_supported

            screen_watcher.configure(self.settings)
            orchestrator.screen_watcher = screen_watcher
            orchestrator.task_id = run.run_id
            orchestrator.vision = bool(
                getattr(self.settings, "screen_watcher_vision", True)
            ) and vision_supported(self.settings.base_url, self.settings.model)
            run.emit({"type": "screen_state", "active": False, "recording": False})

            messages, stale = recent_attachment_messages(messages)
            if stale:
                messages.insert(
                    1,
                    {
                        "role": "system",
                        "content": "Older attachments (text markers only):\n" + "\n".join(stale),
                    },
                )
            messages = multimodal_messages(messages)

            if any(
                msg.get("attachments")
                for msg in messages
            ) and not vision_supported(self.settings.base_url, self.settings.model):
                run.emit(
                    {
                        "type": "error",
                        "run_id": run.run_id,
                        "message": "Image/video attachment needs llama.cpp started with --mmproj. "
                        "Restart with: --mmproj models/gemma-4-E4B-it-mmproj-BF16.gguf",
                    }
                )
                return
            # Prime the local llama-server prompt cache; skip NIM/remote APIs.
            from core.nim import is_local_endpoint

            warmup = getattr(orchestrator, "warmup", None)
            if (
                getattr(self.settings, "agent_warmup", True)
                and is_local_endpoint(self.settings.base_url)
                and callable(warmup)
            ):
                warmup_start = time.monotonic()
                try:
                    await warmup()
                except Exception:  # noqa: BLE001 - warmup must never break a run
                    pass
                finally:
                    runlog.log(
                        {
                            "type": "stage",
                            "stage": "warmup",
                            "ms": round((time.monotonic() - warmup_start) * 1000, 1),
                            "run_id": run.run_id,
                        }
                    )
            runlog.log(
                {
                    "type": "stage",
                    "stage": "setup_total",
                    "ms": round((time.monotonic() - entered) * 1000, 1),
                    "run_id": run.run_id,
                }
            )
            async def _task_deadline() -> None:
                await asyncio.sleep(
                    int(getattr(self.settings, "screen_watcher_task_timeout", 600))
                )
                run.aborted = True
                self._cancel(run)

            deadline_task = asyncio.create_task(_task_deadline())
            first_visible_at: float | None = None
            try:
                async for event in orchestrator.run(messages):
                    if run.aborted:
                        break
                    if first_visible_at is None and event.type in ("text", "reasoning", "tool_start"):
                        first_visible_at = time.monotonic()
                    run.emit(
                        {
                            "type": event.type,
                            "session_id": run.session_id,
                            "run_id": run.run_id,
                            "content": _json_safe(event.content),
                        }
                    )
            finally:
                deadline_task.cancel()
                if runlog.timing_enabled():
                    runlog.log(
                        {
                            "type": "turn_wall",
                            "run_id": run.run_id,
                            "wall_total_ms": round((time.monotonic() - run.created) * 1000, 1),
                            "wall_first_event_ms": (
                                round((first_visible_at - run.created) * 1000, 1)
                                if first_visible_at
                                else None
                            ),
                        }
                    )
            if run.aborted:
                run.emit({"type": "aborted", "run_id": run.run_id})
        except asyncio.CancelledError:
            run.emit({"type": "aborted", "run_id": run.run_id})
            raise
        except Exception as exc:  # noqa: BLE001 - surface failures to the client
            run.emit(
                {
                    "type": "error",
                    "run_id": run.run_id,
                    "message": f"{type(exc).__name__}: {exc}",
                }
            )
        finally:
            # Task-scoped cleanup: watcher and any temporary recording always
            # stop here — final answer, cancel, error and timeout paths alike.
            try:
                from core.screen import screen_recorder, screen_watcher

                actions = await screen_recorder.cleanup(run.run_id)
                screen_watcher.release_task(run.run_id)
                run.emit(
                    {
                        "type": "screen_state",
                        "active": screen_watcher.active,
                        "recording": False,
                        "cleanup": actions,
                    }
                )
            except Exception:  # noqa: BLE001 - cleanup must never break a run
                pass
            _CURRENT_RUN.reset(token)
            run.close()
            with self._lock:
                self._runs.pop(run.run_id, None)

    def abort(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
        if run is None:
            return False
        run.aborted = True
        self._cancel(run)
        return True

    def active_runs(self) -> list[str]:
        with self._lock:
            return list(self._runs)

    # ── models ──────────────────────────────────────────────────────────
    def providers(self) -> dict[str, Any]:
        from core.provider_catalog import catalog

        return catalog(self.settings)

    def switch_model(self, provider_id: str, model: str) -> tuple[bool, str]:
        from core.provider_catalog import switch

        return switch(self.settings, provider_id, model)


__all__ = ["AgentRun", "AgentRuntime"]
