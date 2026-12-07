from __future__ import annotations

from core.orchestrator import _has_realtime_signal


def test_vague_plan_price_question_triggers_search() -> None:
    assert _has_realtime_signal("if any plan is here 449") is True
    assert _has_realtime_signal("plan 399 jio") is True
    assert _has_realtime_signal("₹449 postpaid options") is True


def test_generic_planning_question_does_not_trigger_search() -> None:
    assert _has_realtime_signal("help me plan my weekend") is False
