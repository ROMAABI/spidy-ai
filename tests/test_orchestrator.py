from __future__ import annotations

import asyncio

from core.orchestrator import _has_realtime_signal, decide_search


def test_vague_plan_price_question_triggers_search() -> None:
    assert _has_realtime_signal("if any plan is here 449") is True
    assert _has_realtime_signal("plan 399 jio") is True
    assert _has_realtime_signal("₹449 postpaid options") is True


def test_generic_planning_question_does_not_trigger_search() -> None:
    assert _has_realtime_signal("help me plan my weekend") is False


def test_what_is_question_uses_judge_instead_of_heuristic() -> None:
    seen: list[str] = []

    class FakeJudge:
        async def complete(self, prompt: str, **_kwargs):
            seen.append(prompt)
            return "NO"

    needs, queries = asyncio.run(
        decide_search("What is the difference between HTTP/1.1 and HTTP/2?", FakeJudge())
    )
    assert len(seen) == 1
    assert needs is False
    assert queries == []


def test_judge_timeout_fails_open_to_no_search(monkeypatch) -> None:
    import core.orchestrator as orch
    from utils import runlog

    monkeypatch.setattr(orch, "_JUDGE_TIMEOUT", 0.01)
    monkeypatch.delenv("SPIDY_TIMING", raising=False)
    logged: list[dict] = []
    monkeypatch.setattr(runlog, "log", lambda rec: logged.append(dict(rec)))

    class SlowJudge:
        async def complete(self, prompt: str, **_kwargs):
            await asyncio.sleep(0.2)
            return "YES"

    needs, queries = asyncio.run(
        decide_search("What is TCP?", SlowJudge())
    )
    assert needs is False
    assert queries == []
    assert any(
        r.get("type") == "search_skipped"
        and r.get("stage") == "judge"
        and r.get("reason") == "timeout"
        for r in logged
    )
