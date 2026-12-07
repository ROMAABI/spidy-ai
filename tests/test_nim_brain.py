from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import config.settings as settings_module
from config.settings import Settings
from core import nim
from core.nim import NIM_BASE_URL
from core.providers import NativeToolProvider

ORDER = [
    "nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
]


@pytest.fixture()
def crosshair_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "crosshair-ai"
    directory.mkdir()
    monkeypatch.setenv("SPIDY_CROSSHAIR_CONFIG_DIR", str(directory))
    for name in (
        "SPIDY_NVIDIA_API_KEY",
        "NVIDIA_API_KEY",
        "SPIDY_API_KEY",
        "SPIDY_MODEL",
        "SPIDY_BASE_URL",
        "SPIDY_BRAIN",
    ):
        monkeypatch.delenv(name, raising=False)
    return directory


@pytest.fixture()
def spidy_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config" / "config.toml"
    monkeypatch.setattr(settings_module, "config_file", lambda: path)
    return path


def _write_settings(directory: Path, **overrides: object) -> None:
    data: dict[str, object] = {
        "primary_api_key_id": "key-test-1",
        "api_keys": [{"id": "key-test-1", "name": "Primary"}],
        "model_order": ORDER,
        "temperature": 0.15,
        "max_output_tokens": 1024,
    }
    data.update(overrides)
    (directory / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def test_load_uses_crosshair_brain_by_default(
    crosshair_dir: Path, spidy_config: Path
) -> None:
    _write_settings(crosshair_dir)
    settings = Settings.load()

    assert settings.brain == "nim"
    assert settings.base_url == NIM_BASE_URL
    assert settings.model == ORDER[0]
    assert settings.temperature == 0.15
    assert settings.agent_max_tokens == 1024


def test_crosshair_key_is_not_persisted(
    crosshair_dir: Path, spidy_config: Path
) -> None:
    _write_settings(crosshair_dir)
    (crosshair_dir / "config.toml").write_text(
        'nvidia_api_key = "nvapi-test-secret"\n', encoding="utf-8"
    )

    settings = Settings.load()
    assert settings.api_key == "nvapi-test-secret"
    settings.save_config()

    text = spidy_config.read_text(encoding="utf-8")
    assert "nvapi-test-secret" not in text
    assert "api_key = \"\"" in text
    assert Settings.load().api_key == "nvapi-test-secret"


def test_keyring_lookup_uses_crosshair_primary_account(
    crosshair_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_settings(crosshair_dir)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        calls.append(command)
        if command[-1] == "nvidia_api_key_key-test-1":
            return SimpleNamespace(returncode=0, stdout="nvapi-from-keyring\n", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(nim.subprocess, "run", fake_run)
    assert nim.resolve_api_key() == "nvapi-from-keyring"
    assert calls[0][-1] == "nvidia_api_key_key-test-1"


def test_provider_catalog_has_no_local_brain(
    crosshair_dir: Path, spidy_config: Path
) -> None:
    _write_settings(crosshair_dir)
    from core.provider_catalog import catalog

    payload = catalog(Settings.load())

    assert payload["default"] == "nvidia-nim"
    assert payload["active"]["provider"] == "nvidia-nim"
    assert [p["id"] for p in payload["providers"]] == ["nvidia-nim"]
    assert [m["name"] for m in payload["providers"][0]["models"]] == ORDER


def test_native_payload_omits_local_sampling_fields(
    crosshair_dir: Path, spidy_config: Path
) -> None:
    _write_settings(crosshair_dir)
    settings = Settings.load()
    payload = NativeToolProvider(settings)._payload(
        [{"role": "user", "content": "hi"}], [], stream=False
    )

    assert payload["model"] == ORDER[0]
    assert "cache_prompt" not in payload
    assert "repeat_penalty" not in payload
    assert payload["temperature"] == 0.15


def test_cli_does_not_touch_local_llama_server_for_nim() -> None:
    from app import cli

    calls: list[object] = []

    def fake_run(*args: object, **_kwargs: object) -> object:
        calls.append(args)
        raise AssertionError("no systemctl call should be made")

    import subprocess

    original = subprocess.run
    try:
        subprocess.run = fake_run  # type: ignore[assignment]
        assert cli._ensure_server(NIM_BASE_URL) is True
    finally:
        subprocess.run = original  # type: ignore[assignment]
    assert calls == []


def test_explicit_local_brain_still_loads_legacy_endpoint(
    crosshair_dir: Path, spidy_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_settings(crosshair_dir)
    spidy_config.parent.mkdir(parents=True, exist_ok=True)
    spidy_config.write_text(
        '[server]\nbase_url = "http://127.0.0.1:8080"\n'
        '[model]\nname = "local-gguf"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("SPIDY_BRAIN", "local")
    monkeypatch.setattr("app.lifecycle.get_loaded_model", lambda *_a, **_k: None)

    settings = Settings.load()

    assert settings.brain == "local"
    assert settings.base_url == "http://127.0.0.1:8080"
    assert settings.model == "local-gguf"


def test_chat_pump_uses_native_provider_for_nim(
    crosshair_dir: Path, spidy_config: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from core import webui
    from core.providers import NativeToolProvider, ProviderEvent
    from sessions.store import SessionStore

    monkeypatch.setenv("SPIDY_NVIDIA_API_KEY", "test-key")
    monkeypatch.setattr("app.lifecycle.get_server_context_limit", lambda *_a, **_k: 32_768)

    store = SessionStore(tmp_path / "sessions.sqlite3")
    server = webui.SpidyWebServer(Settings(), port=0, store=store, dist=tmp_path)
    monkeypatch.setattr(
        server,
        "build_messages",
        lambda _sid, _ctx: [{"role": "user", "content": "hi"}],
    )
    monkeypatch.setattr(server, "queue_title", lambda *_a, **_k: None)

    async def fake_native_stream(self, messages, tools, **_kwargs):
        yield ProviderEvent("text", text="hello from nim")

    async def fake_local_stream(*_args, **_kwargs):
        raise AssertionError("the local /completion path must not be used for NIM")
        yield ""  # pragma: no cover

    monkeypatch.setattr(NativeToolProvider, "stream", fake_native_stream)
    monkeypatch.setattr(webui.LlamaClient, "stream_chat", fake_local_stream)

    events: list[dict] = []

    class Handler:
        def emit(self, event: dict) -> None:
            events.append(event)

        def emit_done(self) -> None:
            events.append({"type": "finished"})

    asyncio.run(server._pump_chat(Handler(), "session-id"))

    assert any(event.get("content") == "hello from nim" for event in events)
    assert any(event.get("type") == "finished" for event in events)


def test_context_limit_uses_model_capability(
    crosshair_dir: Path, spidy_config: Path
) -> None:
    _write_settings(crosshair_dir)
    settings = Settings.load()

    assert settings.model == ORDER[0]
    assert settings.context_limit == 1_000_000
