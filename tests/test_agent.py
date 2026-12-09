from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from config.settings import Settings
from core.agent import AgentOrchestrator
from core.permissions import PermissionManager
from core.providers import ContextOverflowError, ProviderEvent, ToolCall
from core.tooling import ToolRegistry, ToolResult, ToolSpec
from core.tools import WorkspaceTools
from sessions.store import SessionStore

try:
    from tests.helpers import FakeProvider
except ImportError:  # pragma: no cover - direct test-dir execution
    from helpers import FakeProvider


def make_agent(tmp_path: Path, scripts, **kwargs) -> tuple[AgentOrchestrator, SessionStore, str, FakeProvider]:
    settings = Settings(
        workspace_dir=str(tmp_path),
        permission_mode="auto",
        context_limit=100_000,
        agent_max_steps=kwargs.pop("max_steps", 6),
    )
    store = SessionStore(tmp_path / "sessions.sqlite3")
    session_id = store.create_session("Test")
    store.add_message(session_id, "user", "do the thing")
    agent = AgentOrchestrator(
        settings=settings,
        tools=WorkspaceTools(root_dir=tmp_path),
        store=store,
        session_id=session_id,
        max_steps=settings.agent_max_steps,
        **kwargs,
    )
    provider = FakeProvider(scripts)
    agent.provider = provider
    return agent, store, session_id, provider


async def collect(agent: AgentOrchestrator, store: SessionStore, session_id: str):
    return [
        event
        async for event in agent.run(store.context_messages(session_id))
    ]


def test_agent_writes_file_and_completes(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent("text", text="Writing the file."),
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="write",
                        arguments={"path": "hello.py", "content": "print('hi')\n"},
                    )
                ],
            ),
            ProviderEvent("done", finish_reason="tool_calls"),
        ],
        [ProviderEvent("text", text="Done: created hello.py."), ProviderEvent("done")],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert (tmp_path / "hello.py").read_text() == "print('hi')\n"
    types = [event.type for event in events]
    assert "tool_start" in types and "tool_finish" in types
    assert events[-1].type == "complete"
    assert events[-1].content == "Done: created hello.py."

    stored = store.messages(session_id)
    roles = [message["role"] for message in stored]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert stored[1]["metadata"]["tool_calls"][0]["id"] == "c1"
    assert stored[2]["tool_call_id"] == "c1"


def test_agent_handles_multiple_tools_in_order(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("AAA\n")
    (tmp_path / "b.txt").write_text("BBB\n")
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="read", arguments={"path": "a.txt"}),
                    ToolCall(id="c2", name="read", arguments={"path": "b.txt"}),
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Both read."), ProviderEvent("done")],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))
    finishes = [e for e in events if e.type == "tool_finish"]
    assert [e.content["id"] for e in finishes] == ["c1", "c2"]
    tool_messages = [m for m in store.messages(session_id) if m["role"] == "tool"]
    assert "AAA" in tool_messages[0]["content"]
    assert "BBB" in tool_messages[1]["content"]


def test_zero_max_steps_removes_tool_step_cap(tmp_path: Path) -> None:
    """0 means unlimited: more than ten distinct tool calls still complete."""
    for index in range(14):
        (tmp_path / f"file-{index}.txt").write_text(f"content {index}\n")
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id=f"c{index}",
                        name="read",
                        arguments={"path": f"file-{index}.txt"},
                    )
                ],
            ),
            ProviderEvent("done", finish_reason="tool_calls"),
        ]
        for index in range(14)
    ]
    scripts.append([ProviderEvent("text", text="Finished."), ProviderEvent("done")])

    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=0)
    assert agent.max_steps == 0

    events = asyncio.run(collect(agent, store, session_id))
    finishes = [event for event in events if event.type == "tool_finish"]
    assert len(finishes) == 14
    assert provider.calls == 15
    assert events[-1].type == "complete"
    assert events[-1].content == "Finished."
    assert not any("step limit" in str(event.content).lower() for event in events)


def test_reasoning_only_step_completes_the_task(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("AAA\n")
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a.txt"})],
            ),
            ProviderEvent("done", finish_reason="tool_calls"),
        ],
        [
            ProviderEvent("reasoning", text="The file contains AAA."),
            ProviderEvent("done", finish_reason="stop"),
        ],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert events[-1].type == "complete"
    assert events[-1].content == "The file contains AAA."
    assert "stopped without a final answer" not in events[-1].content


def test_agent_denied_permission_does_not_run_tool(tmp_path: Path) -> None:
    async def deny(request):
        return "deny"

    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="bash",
                        arguments={"command": "touch denied.txt"},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Could not run the command."), ProviderEvent("done")],
    ]
    permission = PermissionManager(mode="ask", approval=deny)
    agent, store, session_id, _ = make_agent(
        tmp_path, scripts, permission=permission
    )
    events = asyncio.run(collect(agent, store, session_id))
    assert not (tmp_path / "denied.txt").exists()
    finish = [e for e in events if e.type == "tool_finish"][0]
    assert not finish.content["ok"]
    assert "denied" in finish.content["result"].lower()


def test_agent_reports_malformed_arguments(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="write", arguments={}, error="bad JSON")
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Recovered."), ProviderEvent("done")],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))
    finish = [e for e in events if e.type == "tool_finish"][0]
    assert "bad JSON" in finish.content["result"]
    # The model did not acknowledge the failed write, so the final answer is
    # annotated instead of silently presenting "Recovered." as success.
    assert "Completion not verified" in events[-1].content
    assert "Recovered." in events[-1].content


def test_agent_unknown_tool_is_reported(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="nope", arguments={})],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Unknown tool."), ProviderEvent("done")],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))
    finish = [e for e in events if e.type == "tool_finish"][0]
    assert "Unknown tool" in finish.content["result"]


def test_agent_max_steps_finalizes(tmp_path: Path) -> None:
    call = ProviderEvent(
        "tool_calls",
        tool_calls=[ToolCall(id="c1", name="list_dir", arguments={"path": "."})],
    )
    scripts = [
        [call, ProviderEvent("done")],
        [call, ProviderEvent("done")],
        [ProviderEvent("text", text="Step limit summary."), ProviderEvent("done")],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=2)
    events = asyncio.run(collect(agent, store, session_id))
    assert events[-1].type == "complete"
    assert events[-1].content == "Step limit summary."
    assert provider.calls == 3


def test_agent_context_overflow_compacts_and_retries(tmp_path: Path) -> None:
    class Compactor:
        def __init__(self):
            self.calls = 0

        def should_compact(self, *args, **kwargs):
            return False

        async def compact(self, messages, reason="auto"):
            self.calls += 1
            from core.compaction import CompactionResult

            return CompactionResult(
                messages=[{"role": "system", "content": "summary"}, *messages[-1:]],
                summary="summary",
                removed=1,
                before_tokens=100,
                after_tokens=50,
                reason=reason,
            )

    class OverflowOnce(FakeProvider):
        async def stream(self, messages, tools, **kwargs):
            if self.calls == 0:
                self.calls += 1
                raise ContextOverflowError("too long")
            self.calls += 1
            yield ProviderEvent("text", text="Recovered from overflow.")
            yield ProviderEvent("done")

    agent, store, session_id, _ = make_agent(tmp_path, [])
    compactor = Compactor()
    agent.compactor = compactor
    provider = OverflowOnce([])
    agent.provider = provider
    events = asyncio.run(collect(agent, store, session_id))
    assert compactor.calls == 1
    assert events[-1].content == "Recovered from overflow."
    assert store.get_summary(session_id) == "summary"
    assert any(
        m["role"] == "system" and (m.get("metadata") or {}).get("kind") == "checkpoint"
        for m in store.messages(session_id)
    )


def test_cancel_mid_tool_persists_matching_tool_message(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="slow", arguments={})],
                finish_reason="tool_calls",
            ),
            ProviderEvent("done", finish_reason="tool_calls"),
        ]
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)

    async def slow(context, args):
        await asyncio.sleep(30)
        return ToolResult.success("finished")

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="slow",
            description="Never finishes in time",
            parameters={"type": "object", "properties": {}},
            handler=slow,
            permission="read",
        )
    )
    agent.registry = registry
    agent.permission = PermissionManager(mode="auto")

    started = asyncio.Event()

    async def consume() -> None:
        async for event in agent.run(store.context_messages(session_id)):
            if event.type == "tool_start":
                started.set()

    async def run() -> None:
        task = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())

    messages = store.messages(session_id)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool"]
    assert messages[-1]["tool_call_id"] == "c1"
    assert "did not complete" in messages[-1]["content"]


def test_agent_stops_after_repeated_identical_calls(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hello\n", encoding="utf-8")
    call = ToolCall(id="c1", name="read", arguments={"path": "notes.txt"})
    script = [
        ProviderEvent(
            "tool_calls",
            tool_calls=[call],
            finish_reason="tool_calls",
        ),
        ProviderEvent("done", finish_reason="tool_calls"),
    ]
    agent, store, session_id, _ = make_agent(tmp_path, [script], max_steps=10)

    events = asyncio.run(collect(agent, store, session_id))

    warnings = [event for event in events if event.type == "loop_warning"]
    assert warnings
    assert warnings[0].content["repeat_count"] == 3
    # Four identical rounds, then a loop-stop summary instead of 10 rounds.
    tool_messages = [m for m in store.messages(session_id) if m["role"] == "tool"]
    assert len(tool_messages) == 4
    assert events[-1].type == "complete"
    assert "repeated without making progress" in events[-1].content


def test_agent_nudges_success_claim_after_blocking_failure(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="bash", arguments={"command": "false"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Task completed."), ProviderEvent("done")],
        [
            ProviderEvent(
                "text",
                text="I could not complete the task: the command failed with exit code 1.",
            ),
            ProviderEvent("done"),
        ],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 3
    assert any(event.type == "completion_warning" for event in events)
    assert "could not complete" in events[-1].content
    assert events[-1].content != "Task completed."


def test_agent_empty_final_after_failure_returns_honest_summary(tmp_path: Path) -> None:
    empty = [ProviderEvent("text", text=""), ProviderEvent("done")]
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="bash", arguments={"command": "false"})
                ],
            ),
            ProviderEvent("done"),
        ],
        empty,
        empty,
        empty,
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 4
    assert "could not confirm" in events[-1].content
    assert "bash" in events[-1].content
    assert "Task completed." not in events[-1].content


def test_agent_accepts_failure_acknowledgement_without_retry(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="bash", arguments={"command": "false"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "text",
                text="I could not complete the task because the command failed.",
            ),
            ProviderEvent("done"),
        ],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 2
    assert not any(event.type == "completion_warning" for event in events)
    assert events[-1].content.startswith("I could not complete")


def test_agent_nonblocking_read_failure_does_not_block_completion(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c1", name="read", arguments={"path": "missing.txt"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Done: created config.py."), ProviderEvent("done")],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 2
    assert not any(event.type == "completion_warning" for event in events)
    assert events[-1].content == "Done: created config.py."


def test_agent_resolves_failure_after_same_command_succeeds(tmp_path: Path) -> None:
    check = ToolCall(id="c1", name="bash", arguments={"command": "test -f marker"})
    scripts = [
        [
            ProviderEvent("tool_calls", tool_calls=[check]),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="write",
                        arguments={"path": "marker", "content": "ok\n"},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c3", name="bash", arguments={"command": "test -f marker"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "text",
                text="Task completed: created marker and verified it with test -f.",
            ),
            ProviderEvent("done"),
        ],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 4
    assert not any(event.type == "completion_warning" for event in events)
    assert events[-1].content.startswith("Task completed")


def test_agent_rechecks_when_files_change_after_verification(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="write",
                        arguments={"path": "hello.py", "content": 'print("ORANGE-42")\n'},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c2", name="bash", arguments={"command": "python hello.py"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="write",
                        arguments={"path": "hello.py", "content": "ORANGE-42\n"},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="The task is complete."), ProviderEvent("done")],
        [
            ProviderEvent(
                "text",
                text="I re-ran the script and it now fails; the task is not complete.",
            ),
            ProviderEvent("done"),
        ],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=8)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 5
    warnings = [event for event in events if event.type == "completion_warning"]
    assert any(event.content.get("reason") == "stale_verification" for event in warnings)
    assert "not complete" in events[-1].content


def test_agent_annotates_stale_success_after_retry(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="write",
                        arguments={"path": "hello.py", "content": 'print("ORANGE-42")\n'},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(id="c2", name="bash", arguments={"command": "python hello.py"})
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="write",
                        arguments={"path": "hello.py", "content": "ORANGE-42\n"},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="Task completed."), ProviderEvent("done")],
        [ProviderEvent("text", text="Task completed."), ProviderEvent("done")],
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=8)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 5
    assert "Completion not verified" in events[-1].content
    assert "files were changed after the last successful check" in events[-1].content


def test_success_claim_negation_is_local() -> None:
    assert AgentOrchestrator._claims_success(
        "No further steps are required. The task is complete."
    )
    assert AgentOrchestrator._claims_success("Task completed.")
    assert not AgentOrchestrator._claims_success("The task is not completed.")
    assert not AgentOrchestrator._claims_success("The task was never finished.")


def test_agent_warmup_uses_its_system_prompt_and_tools(tmp_path: Path) -> None:
    agent, _store, _session, _provider = make_agent(tmp_path, [])
    seen: dict[str, object] = {}

    async def fake_warmup(messages, tools):
        seen["messages"] = messages
        seen["tools"] = tools
        return True

    agent.provider.warmup = fake_warmup  # type: ignore[attr-defined]
    assert asyncio.run(agent.warmup()) is True

    messages = seen["messages"]
    assert messages[0]["role"] == "system"
    assert messages[0]["content"] == agent.system_prompt
    assert messages[1]["role"] == "user"
    assert [tool["function"]["name"] for tool in seen["tools"]] == [
        spec.name for spec in agent.registry.specs()
    ]


def test_agent_warmup_is_best_effort(tmp_path: Path) -> None:
    agent, _store, _session, _provider = make_agent(tmp_path, [])

    async def broken_warmup(messages, tools):
        raise RuntimeError("server down")

    agent.provider.warmup = broken_warmup  # type: ignore[attr-defined]
    assert asyncio.run(agent.warmup()) is False


def _text_script(text: str) -> list[ProviderEvent]:
    return [ProviderEvent("text", text=text), ProviderEvent("done")]


def test_corrected_bash_command_clears_the_earlier_failure(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="bash", arguments={"command": "rm d"})],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c2", name="bash", arguments={"command": "rm -r d"})],
            ),
            ProviderEvent("done"),
        ],
        _text_script("The directory `d` has been removed."),
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=8)
    events = asyncio.run(collect(agent, store, session_id))

    assert provider.calls == 3
    assert not (tmp_path / "d").exists()
    assert not any(event.type == "completion_warning" for event in events)
    assert "Completion not verified" not in events[-1].content


def test_unrelated_success_does_not_clear_a_bash_failure(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="bash",
                        arguments={"command": "mkdir /definitely/not/here/x"},
                    )
                ],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c2", name="bash", arguments={"command": "ls ."})],
            ),
            ProviderEvent("done"),
        ],
        _text_script("The task is complete."),
    ]
    agent, store, session_id, _provider = make_agent(tmp_path, scripts, max_steps=8)
    events = asyncio.run(collect(agent, store, session_id))

    assert "Completion not verified" in events[-1].content


def test_alternating_tool_calls_stop_instead_of_running_to_the_limit(tmp_path: Path) -> None:
    def call(name: str, cid: str) -> list[ProviderEvent]:
        return [
            ProviderEvent(
                "tool_calls", tool_calls=[ToolCall(id=cid, name="bash", arguments={"command": name})]
            ),
            ProviderEvent("done"),
        ]

    scripts = [call("ls", f"c{i}") if i % 2 == 0 else call("pwd", f"c{i}") for i in range(6)]
    scripts.append(_text_script("Done looking around."))
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=10)
    events = asyncio.run(collect(agent, store, session_id))

    warnings = [e for e in events if e.type == "loop_warning"]
    assert warnings
    assert provider.calls < 10


def test_redundant_reads_after_a_change_stop_the_loop(tmp_path: Path) -> None:
    def call(command: str, cid: str) -> list[ProviderEvent]:
        return [
            ProviderEvent(
                "tool_calls", tool_calls=[ToolCall(id=cid, name="bash", arguments={"command": command})]
            ),
            ProviderEvent("done"),
        ]

    scripts = [
        call("mkdir made", "c1"),
        call("ls", "c2"),
        call("ls -l", "c3"),
        call("ls -la", "c4"),
        call("ls -a", "c5"),
        call("ls -lh", "c6"),
        _text_script("Created the directory."),
    ]
    agent, store, session_id, provider = make_agent(tmp_path, scripts, max_steps=10)
    events = asyncio.run(collect(agent, store, session_id))

    warnings = [e for e in events if e.type == "loop_warning"]
    assert any(e.content.get("reason") == "redundant_verification" for e in warnings)
    assert provider.calls < 10
    assert (tmp_path / "made").is_dir()


def test_reads_before_any_change_are_not_treated_as_redundant(tmp_path: Path) -> None:
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="bash", arguments={"command": "ls"})],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c2", name="bash", arguments={"command": "ls -l"})],
            ),
            ProviderEvent("done"),
        ],
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c3", name="bash", arguments={"command": "mkdir made"})],
            ),
            ProviderEvent("done"),
        ],
        _text_script("Created the directory."),
    ]
    agent, store, session_id, _provider = make_agent(tmp_path, scripts, max_steps=10)
    events = asyncio.run(collect(agent, store, session_id))

    assert not any(
        e.type == "loop_warning" and e.content.get("reason") == "redundant_verification"
        for e in events
    )
    assert (tmp_path / "made").is_dir()


def test_mutating_call_detection() -> None:
    ok = ToolResult.success("")
    assert AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "rm -r x"}), ok
    )
    assert AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "git commit -m wip"}), ok
    )
    assert AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "pip install requests"}), ok
    )
    assert not AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "git status"}), ok
    )
    assert not AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "ls -la"}), ok
    )
    assert not AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="bash", arguments={"command": "rm x"}), ToolResult.failure("nope")
    )
    assert AgentOrchestrator._is_mutating_call(
        ToolCall(id="1", name="write", arguments={"path": "a.txt", "content": "x"}), ok
    )


def test_tool_output_reaches_model_and_ui_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tool_finish event, the tool message the model receives and the
    runlog audit record must carry the exact same output string."""
    import hashlib
    import json as jsonlib

    (tmp_path / "osr.txt").write_text("NAME=\"Arch Linux\"\nID=arch\n")
    log_path = tmp_path / "turns.jsonl"
    monkeypatch.setattr("utils.runlog._PATH", log_path)
    scripts = [
        [
            ProviderEvent(
                "tool_calls",
                tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "osr.txt"})],
            ),
            ProviderEvent("done"),
        ],
        [ProviderEvent("text", text="You're using Arch Linux."), ProviderEvent("done")],
    ]
    agent, store, session_id, _ = make_agent(tmp_path, scripts)
    events = asyncio.run(collect(agent, store, session_id))

    finish = [e for e in events if e.type == "tool_finish"][0]
    ui_output = finish.content["result"]
    stored = [m for m in store.messages(session_id) if m["role"] == "tool"][0]
    assert stored["content"] == ui_output

    records = [jsonlib.loads(line) for line in log_path.read_text().splitlines()]
    tool_records = [r for r in records if r.get("type") == "tool"]
    assert tool_records and tool_records[0]["output"] == ui_output
    assert tool_records[0]["output_sha"] == hashlib.sha256(
        ui_output.encode("utf-8", "replace")
    ).hexdigest()[:16]
    assert tool_records[0]["output_chars"] == len(ui_output)
    # The turn summary records latency numbers.
    turns = [r for r in records if r.get("type") == "turn"]
    assert turns and turns[-1]["outcome"] == "complete"
    assert turns[-1]["tool_calls"] == 1


def test_final_reply_with_code_snippet_executes_no_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a final answer containing filename + code fence must not execute write."""
    target = tmp_path / "demo.py"
    target.write_text("keep_me = True\n", encoding="utf-8")
    snippet = (
        "**Found in `demo.py`:**\n\n"
        "```python\n"
        "# demo.py\n"
        "def __init__(self):\n"
        "    pass\n"
        "```\n"
    )
    settings = Settings(model="test")
    agent = AgentOrchestrator(settings=settings, workspace_dir=str(tmp_path), provider_mode="native")
    import core.providers as providers_mod

    class FakeResp:
        status_code = 200
        text = ""

        async def aread(self) -> None:
            return None

        async def aiter_lines(self):
            yield f"data: {json.dumps({'choices': [{'delta': {'content': snippet}, 'finish_reason': 'stop'}]})}"
            yield "data: [DONE]"

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        def stream(self, *a, **kw):
            class CM:
                async def __aenter__(self):
                    return FakeResp()

                async def __aexit__(self, *a):
                    return None

            return CM()

    monkeypatch.setattr(providers_mod.httpx, "AsyncClient", lambda **kw: FakeHttp())
    store = SessionStore(tmp_path / "s.sqlite3")
    sid = store.create_session()
    agent.store = store
    agent.session_id = sid
    events = asyncio.run(collect(agent, store, sid))
    assert not any(e.type == "tool_start" for e in events)
    assert target.read_text(encoding="utf-8") == "keep_me = True\n"


def test_lazy_tool_groups_and_screen_frame_pruning(tmp_path: Path) -> None:
    agent = AgentOrchestrator(settings=Settings(model="test"), workspace_dir=str(tmp_path))
    assert "## Available Tools" not in agent.system_prompt

    simple = agent._prepare([{"role": "user", "content": "Read pyproject.toml"}])
    simple_names = {t["function"]["name"] for t in agent._tools_for_step(simple)}
    assert {"read", "write", "edit", "bash"} <= simple_names
    assert "gui_click" not in simple_names
    assert "zen_open" not in simple_names
    assert "browser_navigate" not in simple_names

    zen_conv = agent._prepare([{"role": "user", "content": "Open YouTube in Zen browser"}])
    zen_names = {t["function"]["name"] for t in agent._tools_for_step(zen_conv)}
    assert "zen_open" in zen_names
    assert "browser_navigate" in zen_names
    assert "gui_click" not in zen_names

    # Screen frame pruning keeps only the latest 1 screen frame and preserves user images.
    conv = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": [{"type": "text", "text": "user shot"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,u1"}}]},
        {"role": "user", "content": [{"type": "text", "text": "[live screen keyframe]"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,f1"}}]},
        {"role": "assistant", "content": "step1"},
        {"role": "user", "content": [{"type": "text", "text": "[screen after action]"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,f2"}}]},
        {"role": "user", "content": [{"type": "text", "text": "[live screen keyframe]"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,f3"}}]},
    ]
    agent._prune_screen_frames(conv, keep=1)
    urls = [
        msg["content"][1]["image_url"]["url"]
        for msg in conv
        if isinstance(msg.get("content"), list)
    ]
    assert urls == ["data:image/jpeg;base64,u1", "data:image/jpeg;base64,f3"]


def test_tool_group_escape_hatch_unlocks_zen_and_browser_by_step_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If step 1 filtered out zen/browser, calling or requesting them unlocks them for step 2."""
    # Real pattern check: "open youtube" exposes zen & browser tools right away (<= step 2).
    agent_default = AgentOrchestrator(settings=Settings(model="test"), workspace_dir=str(tmp_path))
    default_tools = {
        t["function"]["name"]
        for t in agent_default._tools_for_step(
            agent_default._prepare([{"role": "user", "content": "open youtube"}])
        )
    }
    assert "zen_open" in default_tools
    assert "browser_navigate" in default_tools

    # Escape hatch A: simulate step 1 filtered down to core-only; model requests zen/browser in text.
    class FakeProvider:
        def __init__(self) -> None:
            self.last_provider = "native"
            self.seen_tool_names: list[set[str]] = []

        async def warmup(self, messages, tools) -> bool:
            return False

        async def stream(self, messages, tools, **_kw):
            names = {t["function"]["name"] for t in tools}
            self.seen_tool_names.append(names)
            if len(self.seen_tool_names) == 1:
                yield ProviderEvent(
                    "text",
                    text="I don't have zen_open or browser_navigate tools available right now.",
                )
                yield ProviderEvent("done", finish_reason="stop")
                return
            yield ProviderEvent("text", text="Opened YouTube.")
            yield ProviderEvent("done", finish_reason="stop")

    provider = FakeProvider()
    store1 = SessionStore(tmp_path / "s.sqlite3")
    sid1 = store1.create_session()
    store1.add_message(sid1, "user", "open my video")
    agent = AgentOrchestrator(
        settings=Settings(model="test"),
        workspace_dir=str(tmp_path),
        store=store1,
        session_id=sid1,
    )
    agent.provider = provider  # type: ignore[assignment]
    # Force step 1 to omit optional groups so the escape hatch must unlock them.
    monkeypatch.setattr(agent, "_GROUP_PATTERNS", ())
    events = asyncio.run(collect(agent, store1, sid1))
    assert len(provider.seen_tool_names) == 2
    assert "zen_open" not in provider.seen_tool_names[0]
    assert "zen_open" in provider.seen_tool_names[1]
    assert "browser_navigate" in provider.seen_tool_names[1]
    assert any(e.type == "tool_group_unlocked" for e in events)
    assert any(e.type == "complete" for e in events)

    # Escape hatch B: step 1 filtered out zen/browser, model calls a filtered/prefixed tool -> step 2 gets group instead of failing.
    class FakeCallProvider:
        def __init__(self) -> None:
            self.last_provider = "native"
            self.seen_tool_names: list[set[str]] = []

        async def warmup(self, messages, tools) -> bool:
            return False

        async def stream(self, messages, tools, **_kw):
            names = {t["function"]["name"] for t in tools}
            self.seen_tool_names.append(names)
            if len(self.seen_tool_names) == 1:
                yield ProviderEvent(
                    "tool_calls",
                    tool_calls=[
                        ToolCall(
                            id="c1",
                            name="browser_open_tab",
                            arguments={"url": "https://youtube.com"},
                        )
                    ],
                )
                yield ProviderEvent("done", finish_reason="tool_calls")
                return
            yield ProviderEvent("text", text="Browser group unlocked and ready.")
            yield ProviderEvent("done", finish_reason="stop")

    call_provider = FakeCallProvider()
    store2 = SessionStore(tmp_path / "s2.sqlite3")
    sid2 = store2.create_session()
    store2.add_message(sid2, "user", "open youtube")
    agent2 = AgentOrchestrator(
        settings=Settings(model="test"),
        workspace_dir=str(tmp_path),
        store=store2,
        session_id=sid2,
    )
    agent2.provider = call_provider  # type: ignore[assignment]
    monkeypatch.setattr(agent2, "_GROUP_PATTERNS", ())
    events2 = asyncio.run(collect(agent2, store2, sid2))
    assert len(call_provider.seen_tool_names) == 2
    assert "browser_navigate" not in call_provider.seen_tool_names[0]
    assert "browser_navigate" in call_provider.seen_tool_names[1]
    assert not any(e.type == "completion_warning" for e in events2)
    assert any(e.type == "complete" for e in events2)


def test_text_only_nim_disables_screen_frame_attachment(tmp_path: Path) -> None:
    from core.attachments import vision_supported
    from core.nim import NIM_BASE_URL

    assert vision_supported(NIM_BASE_URL, "nvidia/nemotron-3-ultra-550b-a55b") is False
    assert vision_supported(NIM_BASE_URL, "nvidia/nemotron-3.5-super-vl-120b-a12b") is True

    agent = AgentOrchestrator(settings=Settings(model="test"), workspace_dir=str(tmp_path))
    agent.vision = False
    conv = [{"role": "system", "content": "sys"}, {"role": "user", "content": "open youtube"}]
    agent._attach_tool_frame(
        conv,
        [{"metadata": {"screen_frame": "data:image/jpeg;base64,abc", "screen_ocr": "YouTube search"}}],
    )
    assert not any(isinstance(m.get("content"), list) for m in conv)
    assert any("YouTube search" in str(m.get("content")) for m in conv)
