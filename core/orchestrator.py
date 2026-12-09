from __future__ import annotations

import asyncio
import re
from contextvars import ContextVar
from datetime import datetime

from core.client import LlamaClient
from utils import runlog

_JUDGE_TIMEOUT = 5.0
_LAST_JUDGE_TIMEOUT: ContextVar[bool] = ContextVar("spidy_judge_timeout", default=False)


def reset_judge_timeout() -> None:
    """Clear the per-task search-judge timeout marker before starting a check."""
    _LAST_JUDGE_TIMEOUT.set(False)


def take_judge_timeout() -> bool:
    """Return True if the latest decide_search call failed open due to timeout."""
    timed = _LAST_JUDGE_TIMEOUT.get()
    _LAST_JUDGE_TIMEOUT.set(False)
    return timed

_CURRENT_YEAR = datetime.now().year

_REALTIME_PATTERNS = [
    "latest",
    "current price",
    "current weather",
    "current news",
    "weather",
    "temperature",
    "recent",
    "newest",
    "breaking",
    "news",
    "updated",
    "announced",
    "release date",
    "release",
    "launch",
    "launched",
    "price",
    "pricing",
    "buy",
    "availability",
    "available",
    "in stock",
    "ecommerce",
    "amazon",
    "flipkart",
    "election",
    "winner",
    "score",
    "exam result",
    "match result",
    "election result",
    "upsc",
    "syllabus",
    "candidate",
    "ceo of",
    "president of",
    "prime minister of",
    "chief minister",
    "cm of",
    "minister of",
    "what happened",
    "postpaid",
    "prepaid",
    "family plan",
    "mobile plan",
    "data pack",
    "recharge",
    "jio",
    "airtel",
    "vodafone idea",
]

# "if any plan is here 449" / "plan 399 jio" are shopping questions even though
# they contain no explicit "price" or "latest" keyword.
_PLAN_PRICE_RE = re.compile(r"\bplan\b.*\b\d{2,6}\b|\b\d{2,6}\b.*\bplan\b", re.IGNORECASE)
_MONEY_RE = re.compile(r"(?:₹|rs\.?|rupees?)\s*\d+|\d+\s*(?:₹|rs\.?|rupees?)", re.IGNORECASE)

_YEAR_RE = re.compile(r"\b(2\d{3})\b")
# "do you know X" / "what is X" about a product or person still needs fresh
# facts; the rewrite step makes the follow-up standalone before searching.
_KNOW_RE = re.compile(
    r"\b(do you know|u know|you know|know about|what is|who is|tell me about)\b",
    re.IGNORECASE,
)

_OFFICE_RE = re.compile(
    r"\b(?:current|incumbent|new|latest|now)?\s*"
    r"(?:who (?:is|was) (?:the )?|what is the current|name (?:the|me) )?"
    r"(chief minister|prime minister|president|governor|mayor|chancellor|"
    r"speaker|minister|head of government|voivode)\s+of\s+(.+)$",
    re.IGNORECASE,
)

_OFFICE_PLURALS = {
    "chief minister": "chief ministers",
    "prime minister": "prime ministers",
    "president": "presidents",
    "governor": "governors",
    "mayor": "mayors",
    "chancellor": "chancellors",
    "speaker": "speakers",
    "minister": "ministers",
    "head of government": "heads of government",
}


def _office_query(question: str) -> str | None:
    """Rewrite office-holder questions to target Wikipedia 'List of ...' pages."""
    match = _OFFICE_RE.search(question.strip())
    if not match:
        return None
    office, place = match.group(1).strip().lower(), match.group(2).strip().rstrip("?!. ")
    office = _OFFICE_PLURALS.get(office, office)
    if not place:
        return None
    return f"List of {office} of {place}"


def _has_realtime_signal(question: str) -> bool:
    lowered = question.lower()
    if any(pattern in lowered for pattern in _REALTIME_PATTERNS):
        return True
    if _PLAN_PRICE_RE.search(question) or _MONEY_RE.search(question):
        return True
    for year in _YEAR_RE.findall(question):
        if int(year) >= _CURRENT_YEAR - 2:
            return True
    return False


def _judge_prompt(question: str) -> str:
    today = datetime.now().strftime("%B %d, %Y")
    return (
        "<start_of_turn>system\n"
        f"Decide whether answering this question requires up-to-date information "
        f"that may fall after a model's training cutoff (current events, recent news, "
        f"new product releases, fresh stats, election results, prices, current office "
        f"holders, etc.). Today's date is {today}.\n"
        f"Reply with exactly YES or NO on the first line. If YES, also output a concise "
        f"search query (under 8 words) on the second line that would surface the current "
        f"facts. For questions about a current office holder, best results often come from "
        f"queries like 'List of <office> of <place>', e.g. 'List of chief ministers of "
        f"Tamil Nadu'.\n"
        "<end_of_turn>\n"
        f"<start_of_turn>user\n{question}<end_of_turn>\n"
        "<start_of_turn>model\n"
        # Prefill a closed thinking channel: the 16-token answer budget is
        # otherwise eaten by the model's thinking process, and the fallback
        # heuristics would decide every search.
        "<|channel>Ok.<channel|>"
    )


async def decide_search(question: str, client: LlamaClient) -> tuple[bool, list[str]]:
    """Return (needs_web_search, candidate_queries_in_priority_order)."""
    import time

    _LAST_JUDGE_TIMEOUT.set(False)
    started = time.monotonic()
    heuristic = _has_realtime_signal(question)
    office_q = _office_query(question)

    # Only explicit realtime/pricing/office-holder signals skip the judge;
    # general "what is / who is / explain" questions go through the cheap judge first.
    if heuristic or office_q:
        if runlog.timing_enabled():
            runlog.log(
                {
                    "type": "search_judge",
                    "mode": "heuristic",
                    "needs": True,
                    "ms": round((time.monotonic() - started) * 1000, 1),
                }
            )
        return True, [office_q, question] if office_q else [question]

    try:
        raw = await asyncio.wait_for(
            client.complete(_judge_prompt(question), n_predict=16, temperature=0.0),
            timeout=_JUDGE_TIMEOUT,
        )
    except asyncio.TimeoutError:
        _LAST_JUDGE_TIMEOUT.set(True)
        runlog.log(
            {
                "type": "search_skipped",
                "stage": "judge",
                "reason": "timeout",
                "timeout_s": _JUDGE_TIMEOUT,
                "ms": round((time.monotonic() - started) * 1000, 1),
            }
        )
        if runlog.timing_enabled():
            runlog.log(
                {
                    "type": "search_judge",
                    "mode": "llm_timeout",
                    "needs": False,
                    "ms": round((time.monotonic() - started) * 1000, 1),
                }
            )
        # Fail open to no-search instead of blocking the turn.
        return False, []
    except Exception:
        if runlog.timing_enabled():
            runlog.log(
                {
                    "type": "search_judge",
                    "mode": "llm_error",
                    "needs": False,
                    "ms": round((time.monotonic() - started) * 1000, 1),
                }
            )
        # Fail open to no-search instead of blocking the turn.
        return False, []
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    first = lines[0].upper() if lines else ""
    if first and first.split()[0].startswith("Y"):
        wants = True
    elif first and first.split()[0].startswith("N"):
        wants = False
    else:
        wants = heuristic
    if office_q:
        wants = True
    if runlog.timing_enabled():
        runlog.log(
            {
                "type": "search_judge",
                "mode": "llm",
                "needs": wants,
                "ms": round((time.monotonic() - started) * 1000, 1),
            }
        )
    if not wants:
        return False, []
    query = ""
    if len(lines) >= 2:
        second = " ".join(lines[1:]).strip()
        second = second.split("<end")[0].strip()
        if second and not second.upper().startswith(("YES", "NO")):
            query = second[:80]
    candidates: list[str] = []
    for candidate in (office_q, query, question):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return True, candidates[:3]