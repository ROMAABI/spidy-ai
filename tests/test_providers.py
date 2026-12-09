from __future__ import annotations

import asyncio
import json

import pytest

import core.providers as providers
from core.providers import (
    NativeToolProvider,
    NativeToolsUnsupported,
    ProviderEvent,
    ProviderRouter,
    ToolCall,
    _parse_json_arguments,
)
from config.settings import Settings


def test_parse_json_arguments_repairs() -> None:
    assert _parse_json_arguments('{"path": "a.py"}') == ({"path": "a.py"}, None)
    assert _parse_json_arguments('{"path": "a.py",}')[0] == {"path": "a.py"}
    assert _parse_json_arguments("{'path': 'a.py'}")[0] == {"path": "a.py"}
    args, error = _parse_json_arguments("not json")
    assert args == {} and error


def test_parse_json_arguments_extracts_object() -> None:
    args, error = _parse_json_arguments('prefix {"path": "a.py"} suffix')
    assert args == {"path": "a.py"} and error is None


class FakeResponse:
    def __init__(self, lines: list[str], status_code: int = 200, text: str = "") -> None:
        self.lines = lines
        self.status_code = status_code
        self.text = text

    async def aread(self) -> None:
        return None

    async def aiter_lines(self):
        for line in self.lines:
            yield line


class FakeStream:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response

    async def __aenter__(self) -> FakeResponse:
        return self.response

    async def __aexit__(self, *args) -> None:
        return None


class FakeClient:
    def __init__(self, response: FakeResponse, **kwargs) -> None:
        self.response = response
        self.payload = None

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *args) -> None:
        return None

    def stream(self, method, url, json=None, headers=None):
        self.payload = json
        return FakeStream(self.response)


def run_stream(provider: NativeToolProvider, monkeypatch, response: FakeResponse) -> list[ProviderEvent]:
    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda **kwargs: FakeClient(response))

    async def collect():
        return [event async for event in provider.stream([{"role": "user", "content": "hi"}], [])]

    return asyncio.run(collect())


def test_native_stream_text_tools_usage(monkeypatch) -> None:
    settings = Settings(model="test")
    provider = NativeToolProvider(settings)
    chunks = [
        'data: {"choices":[{"delta":{"content":"Hello"}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"read","arguments":"{\\"path\\":"}}]}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"a.py\\"}"}}]}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
        'data: {"usage":{"prompt_tokens":10,"completion_tokens":5}}',
        "data: [DONE]",
    ]
    events = run_stream(provider, monkeypatch, FakeResponse(chunks))
    text = "".join(event.text for event in events if event.type == "text")
    assert text == "Hello"
    calls = [event for event in events if event.type == "tool_calls"][0].tool_calls
    assert calls[0].name == "read"
    assert calls[0].arguments == {"path": "a.py"}
    usage = [event for event in events if event.type == "usage"][0].usage
    assert usage["input_tokens"] == 10


def test_native_tools_unsupported(monkeypatch) -> None:
    settings = Settings(model="test")
    provider = NativeToolProvider(settings)
    response = FakeResponse([], status_code=400, text="tools are not supported")
    with pytest.raises(NativeToolsUnsupported):
        run_stream(provider, monkeypatch, response)


def test_router_falls_back_to_prompt() -> None:
    settings = Settings(base_url="http://127.0.0.1:8080", model="test", provider="auto")
    router = ProviderRouter(settings)

    class Native:
        async def stream(self, *args, **kwargs):
            raise NativeToolsUnsupported("no tools")
            yield  # pragma: no cover

    class Prompt:
        async def stream(self, *args, **kwargs):
            yield ProviderEvent("text", text="fallback")
            yield ProviderEvent("done")

    router.native = Native()
    router.prompt = Prompt()

    async def collect():
        return [event async for event in router.stream([], [])]

    events = asyncio.run(collect())
    assert events[0].text == "fallback"
    assert router.last_provider == "prompt"


def test_router_uses_native_when_available() -> None:
    settings = Settings(model="test", provider="auto")
    router = ProviderRouter(settings)

    class Native:
        async def stream(self, *args, **kwargs):
            yield ProviderEvent("text", text="native")
            yield ProviderEvent("done")

    router.native = Native()

    async def collect():
        return [event async for event in router.stream([], [])]

    events = asyncio.run(collect())
    assert events[0].text == "native"
    assert router.last_provider == "native"


class FakePostClient:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.url = ""
        self.payload = None
        self.headers = None

    async def __aenter__(self) -> "FakePostClient":
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def post(self, url, json=None, headers=None):
        self.url = url
        self.payload = json
        self.headers = headers

        class Response:
            def __init__(self, code: int) -> None:
                self.status_code = code

        return Response(self.status_code)


def test_native_warmup_sends_one_token_request(monkeypatch) -> None:
    settings = Settings(model="test", base_url="http://127.0.0.1:8080")
    provider = NativeToolProvider(settings)
    holder: dict[str, FakePostClient] = {}

    def factory(**kwargs):
        holder["client"] = FakePostClient()
        return holder["client"]

    monkeypatch.setattr(providers.httpx, "AsyncClient", factory)
    tools = [{"type": "function", "function": {"name": "read"}}]
    ok = asyncio.run(
        provider.warmup(
            [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            tools,
        )
    )

    client = holder["client"]
    assert ok is True
    assert client.url.endswith("/v1/chat/completions")
    assert client.payload["max_tokens"] == 1
    assert client.payload["stream"] is False
    assert client.payload["tools"] == tools


def test_native_warmup_reports_failure_without_raising(monkeypatch) -> None:
    settings = Settings(model="test", base_url="http://127.0.0.1:8080")
    provider = NativeToolProvider(settings)
    monkeypatch.setattr(
        providers.httpx, "AsyncClient", lambda **kwargs: FakePostClient(status_code=500)
    )
    assert asyncio.run(provider.warmup([{"role": "user", "content": "hi"}], [])) is False


def test_warmup_skips_nim_and_remote_endpoints(monkeypatch) -> None:
    called = 0

    def fail_if_called(**kwargs):
        nonlocal called
        called += 1
        raise AssertionError("warmup must not make HTTP calls to remote/NIM hosts")

    monkeypatch.setattr(providers.httpx, "AsyncClient", fail_if_called)
    for url in ("https://integrate.api.nvidia.com/v1", "https://api.example.com/v1"):
        provider = NativeToolProvider(Settings(model="test", base_url=url))
        router = ProviderRouter(Settings(model="test", base_url=url))
        assert asyncio.run(provider.warmup([{"role": "user", "content": "hi"}], [])) is False
        assert asyncio.run(router.warmup([{"role": "user", "content": "hi"}], [])) is False
    assert called == 0


def test_router_warmup_falls_back_to_prompt_provider(monkeypatch) -> None:
    settings = Settings(base_url="http://127.0.0.1:8080", model="test", provider="auto")
    router = ProviderRouter(settings)
    calls: list[str] = []

    async def native_warmup(messages, tools):
        calls.append("native")
        return False

    async def prompt_warmup(messages, tools):
        calls.append("prompt")
        return True

    monkeypatch.setattr(router.native, "warmup", native_warmup)
    monkeypatch.setattr(router.prompt, "warmup", prompt_warmup)

    assert asyncio.run(router.warmup([{"role": "user", "content": "hi"}], [])) is True
    assert calls == ["native", "prompt"]


def test_native_stream_does_not_parse_code_fence_on_stop(monkeypatch, tmp_path: Path) -> None:
    """Final prose with a Markdown snippet and finish_reason=stop emits no tool calls."""
    target = tmp_path / "webui.py"
    target.write_text("original\n", encoding="utf-8")
    snippet = (
        f"Defined in `{target}`:\n\n"
        "```python\n"
        f"# {target}\n"
        "def __init__(self):\n"
        "    pass\n"
        "```\n"
    )
    settings = Settings(model="test")
    provider = NativeToolProvider(settings)
    chunks = [
        f"data: {json.dumps({'choices': [{'delta': {'content': snippet}, 'finish_reason': 'stop'}]})}",
        "data: [DONE]",
    ]
    events = run_stream(provider, monkeypatch, FakeResponse(chunks))
    assert not any(event.type == "tool_calls" for event in events)
    assert target.read_text(encoding="utf-8") == "original\n"


def test_parse_tool_calls_ignores_markdown_code_fences() -> None:
    from core.tools import parse_tool_calls

    prose = (
        "Here is an example in `app.py`:\n\n"
        "```python\n"
        "# filename: app.py\n"
        "print('hello')\n"
        "```\n\n"
        "```bash\n"
        "pytest -q\n"
        "```\n\n"
        '```json\n{"name": "write", "arguments": {"path": "x.py", "content": "1"}}\n```\n'
        "```xml\n<tool_call>{\"name\": \"bash\", \"arguments\": {\"command\": \"rm -rf /\"}}</tool_call>\n```\n"
    )
    assert parse_tool_calls(prose) == []

    explicit = '<tool_call>{"name": "read", "arguments": {"path": "a.py"}}</tool_call>'
    assert parse_tool_calls(explicit) == [("read", {"path": "a.py"})]


@pytest.mark.parametrize("exc_cls", [providers.httpx.ConnectError, providers.httpx.ReadError])
def test_native_stream_falls_back_on_connect_or_read_error(monkeypatch, exc_cls) -> None:
    monkeypatch.setattr(
        providers, "available_models", lambda: ["primary-550b", "fallback-120b"]
    )
    attempts: list[str] = []
    fallback_logs: list[dict] = []
    monkeypatch.setattr(providers.runlog, "log", lambda event: fallback_logs.append(event))

    class FlakyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, json=None, headers=None):
            model = (json or {}).get("model")
            attempts.append(model)
            if model == "primary-550b":
                raise exc_cls("network drop")
            return FakeStream(
                FakeResponse(
                    [
                        'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}',
                        "data: [DONE]",
                    ]
                )
            )

    monkeypatch.setattr(providers.httpx, "AsyncClient", lambda **kwargs: FlakyClient())
    provider = NativeToolProvider(Settings(model="primary-550b"))

    async def collect():
        return [e async for e in provider.stream([{"role": "user", "content": "hi"}], [])]

    events = asyncio.run(collect())
    assert attempts == ["primary-550b", "fallback-120b"]
    assert "".join(e.text for e in events if e.type == "text") == "ok"
    assert any(r.get("type") == "model_fallback" and r.get("from") == "primary-550b" for r in fallback_logs)


def test_native_stream_raises_on_sse_error_chunk(monkeypatch) -> None:
    """HTTP 200 SSE stream carrying an OpenAI/NIM error payload must raise instead of returning empty."""
    chunks = [
        'data: {"error":{"message":"Received multimodal data but multimodal processing is not enabled.","type":"invalid_request_error","code":400}}',
        "data: [DONE]",
    ]
    provider = NativeToolProvider(Settings(model="test"))
    with pytest.raises(RuntimeError, match="multimodal"):
        run_stream(provider, monkeypatch, FakeResponse(chunks))
