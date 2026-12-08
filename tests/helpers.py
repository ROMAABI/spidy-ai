"""Shared test doubles for agent tests."""

from __future__ import annotations

from typing import Any

from core.providers import ProviderEvent


class FakeProvider:
    """Replay pre-scripted ProviderEvent streams while recording calls and kwargs."""

    def __init__(self, scripts: list[list[ProviderEvent]]) -> None:
        self.scripts = scripts
        self.calls = 0
        self.call_kwargs: list[dict[str, Any]] = []
        self.last_provider = "fake"

    async def stream(self, messages: Any, tools: Any, **kwargs: Any):
        index = min(self.calls, len(self.scripts) - 1)
        self.calls += 1
        self.call_kwargs.append(dict(kwargs))
        for event in self.scripts[index]:
            yield event
