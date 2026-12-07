from __future__ import annotations

from pathlib import Path

import pytest

import core.prompt as prompt


def test_profile_is_injected_into_system_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_home = tmp_path / "config"
    config_home.mkdir()
    config_file = config_home / "config.toml"
    config_file.write_text(
        '[memory]\nprofile = "profile.md"\nas_of = "2026-12-31"\n', encoding="utf-8"
    )
    (config_home / "profile.md").write_text(
        "# User Profile: Abi\n- Location: Cuddalore\n", encoding="utf-8"
    )
    monkeypatch.setattr(prompt, "config_file", lambda: config_file)
    monkeypatch.setattr(prompt, "config_dir", lambda: config_home)

    result = prompt.load_system_prompt()

    assert "Persistent user profile" in result
    assert "as of 2026-12-31" in result
    assert "User Profile: Abi" in result
    assert "Cuddalore" in result


def test_missing_profile_is_harmless(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(prompt, "config_file", lambda: config_file)
    monkeypatch.setattr(prompt, "config_dir", lambda: tmp_path)

    assert prompt.load_user_profile() == ""
    assert "Persistent user profile" not in prompt.load_system_prompt()
