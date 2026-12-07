from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

import core.automation as automation
from core.tooling import build_default_registry


@pytest.fixture()
def automations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "automations"
    monkeypatch.setattr(automation, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(automation, "state_dir", lambda: tmp_path / "state")
    return directory


def test_interval_trigger_due(automations: Path) -> None:
    item = automation.Automation(
        name="check",
        trigger={"every": "30m"},
        steps=[],
        last_run=time.time() - 3600,
    )
    assert automation.is_due(item) is True
    item.last_run = time.time()
    assert automation.is_due(item) is False


def test_cron_trigger_parse(automations: Path) -> None:
    item = automation.Automation(
        name="morning",
        trigger={"cron": "* * * * *"},
        steps=[],
        last_run=time.time() - 3600,
    )
    assert automation.is_due(item) is True
    item.trigger = {"cron": "bad expression"}
    assert automation.is_due(item) is False


@pytest.mark.asyncio
async def test_run_shell_step_and_persist(automations: Path) -> None:
    item = automation.Automation(
        name="date check",
        trigger={"every": "1h"},
        steps=[{"kind": "shell", "command": "printf hello"}],
    )
    automation.save_automation(item)

    outputs = await automation.run_automation(item)

    assert outputs and "hello" in outputs[0]
    assert item.last_run > 0
    assert [entry.id for entry in automation.all_automations()] == [item.id]


def test_remove_automation(automations: Path) -> None:
    item = automation.Automation(name="temp", trigger={"every": "1h"}, steps=[])
    automation.save_automation(item)
    assert automation.remove_automation(item.id) is True
    assert automation.all_automations() == []


def test_automation_tools_registered() -> None:
    names = set(build_default_registry().names())
    assert {
        "automation_list",
        "automation_create",
        "automation_run",
        "automation_remove",
    } <= names
