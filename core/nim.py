"""NVIDIA NIM brain settings, shared with Crosshair AI.

Spidy uses the same NVIDIA NIM endpoint and model order as Crosshair AI by
default. The API key is never written to Spidy's config: it is read from the
environment, Crosshair AI's config, or Crosshair AI's keyring entry.
"""

from __future__ import annotations

import json
import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

NIM_HOST = "https://integrate.api.nvidia.com"
NIM_BASE_URL = f"{NIM_HOST}/v1"
DEFAULT_MODEL_ORDER: tuple[str, ...] = (
    "nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3.5-bolt-e4b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
)
DEFAULT_MODEL = DEFAULT_MODEL_ORDER[0]
DEFAULT_TEMPERATURE = 0.2
DEFAULT_MAX_TOKENS = 2048
# NVIDIA's model card: Nemotron-3-Ultra supports up to 1M tokens of context.
DEFAULT_CONTEXT_LIMIT = 1_000_000
MODEL_CONTEXT_LIMITS: dict[str, int] = {DEFAULT_MODEL: DEFAULT_CONTEXT_LIMIT}
KEYRING_SERVICE = "crosshair-ai"


@dataclass(frozen=True)
class CrosshairConfig:
    model_order: tuple[str, ...]
    api_key_id: str
    temperature: float
    max_output_tokens: int


def config_dir() -> Path:
    override = os.getenv("SPIDY_CROSSHAIR_CONFIG_DIR")
    return Path(override) if override else Path.home() / ".config" / "crosshair-ai"


def is_nim_endpoint(base_url: str) -> bool:
    normalized = (base_url or "").rstrip("/")
    return normalized in (NIM_BASE_URL, NIM_HOST)


def is_local_endpoint(base_url: str) -> bool:
    """True only for local loopback servers (llama-server), never NIM/remote hosts."""
    if not base_url or is_nim_endpoint(base_url):
        return False
    host = (
        urlparse(base_url if "://" in base_url else f"http://{base_url}").hostname or ""
    ).lower()
    return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def chat_completions_url(base_url: str) -> str:
    """Accept both ``…/v1`` and bare-host endpoint forms without doubling /v1."""
    base = (base_url or NIM_BASE_URL).rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def load_crosshair_config() -> CrosshairConfig:
    """Read the model order/sampling defaults Crosshair AI currently uses."""
    data: dict[str, Any] = {}
    try:
        raw = (config_dir() / "settings.json").read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            data = parsed
    except (OSError, json.JSONDecodeError, ValueError):
        pass

    order: list[str] = []
    raw_order = data.get("model_order")
    if isinstance(raw_order, list):
        for item in raw_order:
            if isinstance(item, str) and item.strip() and item not in order:
                order.append(item.strip())
    model_order = tuple(order) or DEFAULT_MODEL_ORDER

    key_id = str(data.get("primary_api_key_id") or "").strip()
    if not key_id:
        keys = data.get("api_keys")
        if isinstance(keys, list) and keys:
            first = keys[0]
            if isinstance(first, dict):
                key_id = str(first.get("id") or "").strip()

    try:
        temperature = float(data.get("temperature", DEFAULT_TEMPERATURE))
    except (TypeError, ValueError):
        temperature = DEFAULT_TEMPERATURE
    try:
        max_tokens = int(data.get("max_output_tokens", DEFAULT_MAX_TOKENS))
    except (TypeError, ValueError):
        max_tokens = DEFAULT_MAX_TOKENS

    return CrosshairConfig(
        model_order=model_order,
        api_key_id=key_id,
        temperature=temperature,
        max_output_tokens=max_tokens,
    )


def available_models(config: CrosshairConfig | None = None) -> list[str]:
    return list((config or load_crosshair_config()).model_order)


def context_limit_for(model: str) -> int | None:
    """Known context window for a model, or None when unspecified."""
    return MODEL_CONTEXT_LIMITS.get(model)


def resolve_api_key(config: CrosshairConfig | None = None) -> str:
    """Resolve the NIM key without ever logging or persisting it."""
    for name in ("SPIDY_NVIDIA_API_KEY", "NVIDIA_API_KEY", "SPIDY_API_KEY"):
        value = (os.getenv(name) or "").strip()
        if value:
            return value

    try:
        raw = (config_dir() / "config.toml").read_text(encoding="utf-8")
        value = str(tomllib.loads(raw).get("nvidia_api_key") or "").strip()
        if value:
            return value
    except (OSError, tomllib.TOMLDecodeError, ValueError, AttributeError):
        pass

    cfg = config or load_crosshair_config()
    accounts = [f"nvidia_api_key_{cfg.api_key_id}"] if cfg.api_key_id else []
    accounts += ["nvidia_api_key", "primary", "Primary"]
    for account in accounts:
        try:
            result = subprocess.run(
                ["secret-tool", "lookup", "service", KEYRING_SERVICE, "account", account],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            break
        value = (result.stdout or "").strip()
        if result.returncode == 0 and value:
            return value
    return ""


__all__ = [
    "NIM_HOST",
    "NIM_BASE_URL",
    "chat_completions_url",
    "DEFAULT_MODEL",
    "DEFAULT_MODEL_ORDER",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_CONTEXT_LIMIT",
    "context_limit_for",
    "CrosshairConfig",
    "available_models",
    "config_dir",
    "is_local_endpoint",
    "is_nim_endpoint",
    "load_crosshair_config",
    "resolve_api_key",
]
