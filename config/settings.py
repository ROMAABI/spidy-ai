from __future__ import annotations

import json
import os
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from core.nim import (
    DEFAULT_CONTEXT_LIMIT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    NIM_BASE_URL,
    context_limit_for,
    is_nim_endpoint,
    load_crosshair_config,
    resolve_api_key,
)
from utils.paths import config_file


def _toml_value(value: Any) -> str:
    """Serialize a Python value as a TOML literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


@dataclass
class Settings:
    brain: str = "nim"  # nim | local (local is a legacy opt-in only)
    base_url: str = NIM_BASE_URL
    model: str = DEFAULT_MODEL
    fast_model: str = ""  # optional small/fast model for search judge, rewrite, and titles
    temperature: float = DEFAULT_TEMPERATURE
    api_key: str = ""
    _api_key_from_crosshair: bool = field(default=False, repr=False, compare=False)
    title: str = "Spidy AI"
    username: str = ""
    theme: str = "opencode"
    searxng_url: str = "http://localhost:8888"
    searxng_deep_read: bool = True
    search_region: str = "India"
    agent_mode: bool = True
    workspace_dir: str = "~"
    agent_max_steps: int = 0  # 0 = unlimited; loop guards stop runaway tools
    agent_confirm_commands: bool = False
    agent_max_tokens: int = DEFAULT_MAX_TOKENS
    agent_parallel_tools: int = 4
    agent_tool_timeout: int = 180
    window_manage_blocklist: list[str] = field(
        default_factory=lambda: ["zen", "zen-browser"]
    )
    # Live screen awareness for agent tasks (memory only, never written to disk).
    screen_watcher_enabled: bool = True
    screen_watcher_vision: bool = True
    screen_watcher_fps: float = 2.0
    screen_watcher_seconds: int = 10
    screen_watcher_max_width: int = 1280
    screen_watcher_task_timeout: int = 600
    screen_watcher_monitor: str = ""
    screen_watcher_blocklist: list[str] = field(
        default_factory=lambda: ["keepassxc", "bitwarden", "1password", "password", "sign in", "login", "bank", "zoom", "meet.google.com", "microsoft teams"]
    )
    screen_record_enabled: bool = True
    audio_max_volume: int = 100
    notify_max_per_minute: int = 5
    voice_input_enabled: bool = False
    voice_input_hotkey: str = "ALT+V"
    voice_input_max_seconds: int = 15
    provider: str = "auto"  # auto | native | prompt
    agent_warmup: bool = True
    context_limit: int = DEFAULT_CONTEXT_LIMIT
    compact_threshold: float = 0.8
    compact_keep_tokens: int = 4_000
    permission_mode: str = "auto"  # auto | ask | readonly
    permission_rules: list[str] = field(default_factory=list)
    mcp_enabled: bool = True
    mcp_config: str = ".spidy/mcp.json"
    lsp_enabled: bool = True
    skills_enabled: bool = True
    skills_dirs: list[str] = field(default_factory=list)
    # Personal RAG memory: relative paths resolve inside the config directory.
    profile_path: str = "profile.md"
    profile_as_of: str = "2026-12-31"
    # Voice output via edge-tts (Tamil Pallavi by default).
    tts_enabled: bool = True
    tts_voice: str = "ta-IN-PallaviNeural"
    tts_rate: str = "+30%"
    tts_volume: str = "+100%"
    tts_boost: float = 2.5  # software gain applied to the rendered speech
    tts_executable: str = str(Path.home() / ".venv" / "tts" / "bin" / "edge-tts")

    @classmethod
    def load(cls) -> "Settings":
        settings = cls()
        path = config_file()
        data: dict[str, Any] = {}
        if path.exists():
            data = tomllib.loads(path.read_text())

        settings.brain = str(data.get("brain", {}).get("provider", settings.brain)).lower()
        settings.fast_model = str(
            data.get("brain", {}).get("fast_model")
            or data.get("model", {}).get("fast_model")
            or settings.fast_model
        ).strip()
        settings.title = data.get("ui", {}).get("title", settings.title)
        settings.username = data.get("ui", {}).get("name", settings.username)
        settings.theme = data.get("ui", {}).get("theme", settings.theme)
        settings.searxng_url = data.get("search", {}).get("searxng_url", settings.searxng_url)
        settings.searxng_deep_read = data.get("search", {}).get("deep_read", settings.searxng_deep_read)
        settings.search_region = data.get("search", {}).get("region", settings.search_region)

        agent = data.get("agent", {})
        settings.agent_mode = agent.get("enabled", settings.agent_mode)
        settings.workspace_dir = agent.get("workspace_dir", settings.workspace_dir)
        try:
            settings.agent_max_steps = max(0, int(agent.get("max_steps", settings.agent_max_steps)))
        except (TypeError, ValueError):
            pass
        settings.agent_confirm_commands = agent.get("confirm_commands", settings.agent_confirm_commands)
        settings.agent_max_tokens = agent.get("max_tokens", settings.agent_max_tokens)
        settings.agent_parallel_tools = agent.get("parallel_tools", settings.agent_parallel_tools)
        settings.agent_tool_timeout = agent.get("tool_timeout", settings.agent_tool_timeout)
        settings.provider = agent.get("provider", settings.provider)
        settings.agent_warmup = agent.get("warmup", settings.agent_warmup)
        explicit_context = agent.get("context_limit")
        settings.context_limit = (
            explicit_context if explicit_context is not None else settings.context_limit
        )
        settings.compact_threshold = agent.get("compact_threshold", settings.compact_threshold)
        settings.compact_keep_tokens = agent.get("compact_keep_tokens", settings.compact_keep_tokens)

        window_manage = data.get("window_manage", {})
        blocklist = window_manage.get("blocklist")
        if isinstance(blocklist, list):
            settings.window_manage_blocklist = [str(item) for item in blocklist]

        watcher = data.get("screen_watcher", {})
        settings.screen_watcher_enabled = bool(watcher.get("enabled", settings.screen_watcher_enabled))
        settings.screen_watcher_vision = bool(watcher.get("vision", settings.screen_watcher_vision))
        try:
            settings.screen_watcher_fps = max(0.2, min(float(watcher.get("fps", settings.screen_watcher_fps)), 10))
            settings.screen_watcher_seconds = max(1, int(watcher.get("seconds", settings.screen_watcher_seconds)))
            settings.screen_watcher_max_width = max(320, int(watcher.get("max_width", settings.screen_watcher_max_width)))
            settings.screen_watcher_task_timeout = max(30, int(watcher.get("task_timeout", settings.screen_watcher_task_timeout)))
        except (TypeError, ValueError):
            pass
        settings.screen_watcher_monitor = str(watcher.get("monitor", settings.screen_watcher_monitor))
        watcher_blocklist = watcher.get("blocklist")
        if isinstance(watcher_blocklist, list):
            settings.screen_watcher_blocklist = [str(item) for item in watcher_blocklist]
        settings.screen_record_enabled = bool(data.get("screen_record", {}).get("enabled", settings.screen_record_enabled))
        audio = data.get("audio", {})
        settings.audio_max_volume = max(0, min(int(audio.get("max_volume", settings.audio_max_volume)), 100))
        settings.notify_max_per_minute = max(1, int(data.get("notify", {}).get("max_per_minute", settings.notify_max_per_minute)))
        voice = data.get("voice_input", {})
        settings.voice_input_enabled = bool(voice.get("enabled", settings.voice_input_enabled))
        settings.voice_input_hotkey = str(voice.get("hotkey", settings.voice_input_hotkey))
        settings.voice_input_max_seconds = max(1, int(voice.get("max_seconds", settings.voice_input_max_seconds)))

        permissions = data.get("permissions", {})
        settings.permission_mode = permissions.get("mode", settings.permission_mode)
        rules = permissions.get("rules", settings.permission_rules)
        if isinstance(rules, list):
            settings.permission_rules = [str(rule) for rule in rules]

        mcp = data.get("mcp", {})
        settings.mcp_enabled = mcp.get("enabled", settings.mcp_enabled)
        settings.mcp_config = mcp.get("config", settings.mcp_config)
        settings.lsp_enabled = data.get("lsp", {}).get("enabled", settings.lsp_enabled)
        skills = data.get("skills", {})
        settings.skills_enabled = skills.get("enabled", settings.skills_enabled)
        skill_dirs = skills.get("dirs", settings.skills_dirs)
        if isinstance(skill_dirs, list):
            settings.skills_dirs = [str(item) for item in skill_dirs]

        memory = data.get("memory", {})
        settings.profile_path = str(memory.get("profile", settings.profile_path))
        settings.profile_as_of = str(memory.get("as_of", settings.profile_as_of))
        if os.getenv("SPIDY_USER_PROFILE"):
            settings.profile_path = os.environ["SPIDY_USER_PROFILE"]

        tts = data.get("tts", {})
        settings.tts_enabled = bool(tts.get("enabled", settings.tts_enabled))
        settings.tts_voice = str(tts.get("voice", settings.tts_voice))
        settings.tts_rate = str(tts.get("rate", settings.tts_rate))
        settings.tts_volume = str(tts.get("volume", settings.tts_volume))
        try:
            settings.tts_boost = float(tts.get("boost", settings.tts_boost))
        except (TypeError, ValueError):
            pass
        settings.tts_executable = str(tts.get("executable", settings.tts_executable))
        env_tts = os.getenv("SPIDY_TTS")
        if env_tts is not None:
            settings.tts_enabled = env_tts.lower() in ("1", "true", "yes", "on")
        settings.tts_voice = os.getenv("SPIDY_TTS_VOICE", settings.tts_voice)
        settings.tts_rate = os.getenv("SPIDY_TTS_RATE", settings.tts_rate)
        settings.tts_volume = os.getenv("SPIDY_TTS_VOLUME", settings.tts_volume)
        env_boost = os.getenv("SPIDY_TTS_BOOST")
        if env_boost:
            try:
                settings.tts_boost = float(env_boost)
            except ValueError:
                pass
        settings.tts_executable = os.getenv("SPIDY_TTS_BIN", settings.tts_executable)

        env_base = os.getenv("SPIDY_BASE_URL")
        env_brain = os.getenv("SPIDY_BRAIN")
        if env_brain:
            settings.brain = env_brain.strip().lower()
        if env_base and not is_nim_endpoint(env_base):
            # An explicit endpoint means the caller (or a test) owns the brain.
            settings.brain = "local"

        if settings.brain != "nim":
            settings.brain = "local"
            settings.base_url = (
                env_base or data.get("server", {}).get("base_url") or settings.base_url
            ).rstrip("/")
            settings.model = str(data.get("model", {}).get("name") or settings.model)
            settings.temperature = data.get("model", {}).get("temperature", settings.temperature)
            settings.api_key = str(data.get("server", {}).get("api_key") or "")
        else:
            crosshair = load_crosshair_config()
            settings.base_url = NIM_BASE_URL
            settings.model = str(
                data.get("brain", {}).get("model") or crosshair.model_order[0]
            )
            settings.temperature = crosshair.temperature
            settings.agent_max_tokens = crosshair.max_output_tokens
            explicit_key = (
                os.getenv("SPIDY_NVIDIA_API_KEY")
                or os.getenv("NVIDIA_API_KEY")
                or os.getenv("SPIDY_API_KEY")
                or str(data.get("server", {}).get("api_key") or "")
            ).strip()
            if explicit_key:
                settings.api_key = explicit_key
            else:
                settings.api_key = resolve_api_key(crosshair)
                settings._api_key_from_crosshair = bool(settings.api_key)

        settings.searxng_url = os.getenv("SEARXNG_URL", settings.searxng_url).rstrip("/")
        settings.search_region = os.getenv("SPIDY_REGION", settings.search_region)
        env_agent = os.getenv("SPIDY_AGENT_MODE")
        if env_agent is not None:
            settings.agent_mode = env_agent.lower() in ("1", "true", "yes", "on")
        env_ws = os.getenv("SPIDY_WORKSPACE")
        if env_ws:
            settings.workspace_dir = env_ws
        settings.provider = os.getenv("SPIDY_PROVIDER", settings.provider).lower()
        env_warmup = os.getenv("SPIDY_WARMUP")
        if env_warmup is not None:
            settings.agent_warmup = env_warmup.lower() in ("1", "true", "yes", "on")
        settings.permission_mode = os.getenv(
            "SPIDY_PERMISSION_MODE", settings.permission_mode
        ).lower()
        env_context = os.getenv("SPIDY_CONTEXT_LIMIT")
        if env_context:
            try:
                settings.context_limit = int(env_context)
            except ValueError:
                pass
        elif settings.brain == "nim" and explicit_context is None:
            # Use the selected model's advertised window unless the user chose one.
            settings.context_limit = (
                context_limit_for(settings.model) or DEFAULT_CONTEXT_LIMIT
            )
        env_model = os.getenv("SPIDY_MODEL")
        if env_model:
            settings.model = env_model
        elif settings.brain == "local":
            # Legacy local mode only: auto-detect the loaded GGUF model.
            try:
                from app.lifecycle import get_loaded_model

                loaded = get_loaded_model(settings.base_url)
                if loaded:
                    settings.model = loaded
            except Exception:
                pass
        env_fast_model = os.getenv("SPIDY_FAST_MODEL")
        if env_fast_model is not None:
            settings.fast_model = env_fast_model.strip()
        settings.theme = os.getenv("SPIDY_THEME", settings.theme)
        return settings

    def with_fast_model(self) -> "Settings":
        """Return settings routed to fast_model when configured, else self."""
        target = (self.fast_model or "").strip()
        if not target or target == self.model:
            return self
        return replace(self, model=target)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("_api_key_from_crosshair", None)
        if data.get("api_key"):
            data["api_key"] = "••••••"
        return data

    def save_model(self, new_model: str) -> None:
        self.model = new_model
        self.save_config()

    def save_endpoint(self, base_url: str, model: str) -> None:
        """Switch provider endpoint and model in one write."""
        self.base_url = (base_url or self.base_url).rstrip("/")
        self.model = model or self.model
        self.brain = "nim" if is_nim_endpoint(self.base_url) else "local"
        self.save_config()

    def save_theme(self, new_theme: str) -> None:
        self.theme = new_theme
        self.save_config()

    def save_searxng_url(self, new_url: str) -> None:
        self.searxng_url = new_url.rstrip("/")
        self.save_config()

    def save_agent_mode(self, enabled: bool) -> None:
        self.agent_mode = enabled
        self.save_config()

    def save_workspace_dir(self, new_dir: str) -> None:
        self.workspace_dir = new_dir
        self.save_config()

    def save_agent_max_steps(self, steps: int) -> None:
        """0 removes the cap; positive values set a step budget."""
        self.agent_max_steps = max(0, min(int(steps), 200))
        self.save_config()

    def save_agent_confirm_commands(self, confirm: bool) -> None:
        self.agent_confirm_commands = confirm
        self.save_config()

    def save_provider(self, provider: str) -> None:
        normalized = provider.lower()
        if normalized not in ("auto", "native", "prompt"):
            raise ValueError("provider must be auto, native, or prompt")
        self.provider = normalized
        self.save_config()

    def save_permission_mode(self, mode: str) -> None:
        normalized = mode.lower()
        if normalized not in ("auto", "ask", "readonly"):
            raise ValueError("permission mode must be auto, ask, or readonly")
        self.permission_mode = normalized
        self.save_config()

    def save_permission_rules(self, rules: list[str]) -> None:
        self.permission_rules = list(rules)
        self.save_config()

    def save_context_limit(self, limit: int) -> None:
        self.context_limit = max(2_000, min(int(limit), 1_000_000))
        self.save_config()

    def save_mcp_enabled(self, enabled: bool) -> None:
        self.mcp_enabled = enabled
        self.save_config()

    def save_lsp_enabled(self, enabled: bool) -> None:
        self.lsp_enabled = enabled
        self.save_config()

    def save_skills_enabled(self, enabled: bool) -> None:
        self.skills_enabled = enabled
        self.save_config()

    def _config_values(self) -> dict[str, dict[str, Any]]:
        """Return the sections this class owns, keyed by TOML table name."""
        return {
            "brain": {
                "provider": self.brain,
                "model": self.model if self.brain == "nim" else "",
                "fast_model": self.fast_model,
            },
            "server": {
                "base_url": self.base_url,
                # A key borrowed from Crosshair AI stays in the keyring.
                "api_key": "" if self._api_key_from_crosshair else self.api_key,
            },
            "model": {
                "name": self.model,
                "temperature": self.temperature,
            },
            "ui": {
                "title": self.title,
                "name": self.username,
                "theme": self.theme,
            },
            "search": {
                "searxng_url": self.searxng_url,
                "deep_read": self.searxng_deep_read,
                "region": self.search_region,
            },
            "agent": {
                "enabled": self.agent_mode,
                "workspace_dir": self.workspace_dir,
                "max_steps": self.agent_max_steps,
                "confirm_commands": self.agent_confirm_commands,
                "max_tokens": self.agent_max_tokens,
                "parallel_tools": self.agent_parallel_tools,
                "tool_timeout": self.agent_tool_timeout,
                "provider": self.provider,
                "warmup": self.agent_warmup,
                "context_limit": self.context_limit,
                "compact_threshold": self.compact_threshold,
                "compact_keep_tokens": self.compact_keep_tokens,
            },
            "permissions": {
                "mode": self.permission_mode,
                "rules": self.permission_rules,
            },
            "mcp": {
                "enabled": self.mcp_enabled,
                "config": self.mcp_config,
            },
            "lsp": {
                "enabled": self.lsp_enabled,
            },
            "skills": {
                "enabled": self.skills_enabled,
                "dirs": self.skills_dirs,
            },
            "memory": {
                "profile": self.profile_path,
                "as_of": self.profile_as_of,
            },
            "tts": {
                "enabled": self.tts_enabled,
                "voice": self.tts_voice,
                "rate": self.tts_rate,
                "volume": self.tts_volume,
                "boost": self.tts_boost,
                "executable": self.tts_executable,
            },
        }

    def save_config(self) -> None:
        """Write config, merging our keys into any existing file.

        Unknown sections and keys written by the user are preserved rather than
        silently discarded. Formatting/comments are not preserved.
        """
        path = config_file()
        path.parent.mkdir(parents=True, exist_ok=True)

        existing: dict[str, Any] = {}
        if path.exists():
            try:
                existing = tomllib.loads(path.read_text(encoding="utf-8"))
            except (OSError, tomllib.TOMLDecodeError):
                existing = {}

        merged: dict[str, Any] = dict(existing)
        for section, values in self._config_values().items():
            current = merged.get(section)
            if not isinstance(current, dict):
                current = {}
            current = dict(current)
            current.update(values)
            merged[section] = current

        lines: list[str] = []
        tables: list[tuple[str, dict[str, Any]]] = []
        for key, value in merged.items():
            if isinstance(value, dict):
                tables.append((key, value))
            else:
                lines.append(f"{key} = {_toml_value(value)}")
        if lines and tables:
            lines.append("")
        for index, (section, values) in enumerate(tables):
            lines.append(f"[{section}]")
            for key, value in values.items():
                lines.append(f"{key} = {_toml_value(value)}")
            if index < len(tables) - 1:
                lines.append("")

        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    def ensure_written(self) -> Path:
        path = config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            self.save_config()
        return path
