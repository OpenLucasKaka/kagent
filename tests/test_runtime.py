import json
import shlex
import sys
import threading

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from kagent.providers.llm import FakeLLMProvider
from kagent.runtime import (
    RuntimeCancellationToken,
    RuntimeSteeringBuffer,
    build_runtime_graph,
    run_runtime_agent,
    runtime_topology,
)
from kagent.runtime import tools as runtime_tools
from kagent.runtime.approval import build_resumable_plan
from kagent.runtime.policy import RuntimePolicy
from kagent.runtime.tools import (
    RuntimeToolSpec,
    default_runtime_tools,
)
from kagent.runtime.types import (
    MAX_ACTION_REASON_CHARS,
    MAX_PLAN_ACTIONS,
    MAX_PLAN_FINAL_ANSWER_CHARS,
)


def test_runtime_entrypoint_is_delegated_to_runtime_agent_module():
    from kagent.runtime.agent import (
        build_runtime_graph as runtime_agent_build_runtime_graph,
    )
    from kagent.runtime.agent import (
        run_runtime_agent as runtime_agent_run_runtime_agent,
    )

    assert build_runtime_graph is runtime_agent_build_runtime_graph
    assert run_runtime_agent is runtime_agent_run_runtime_agent


def test_runtime_graph_runs_codex_style_runtime_through_langgraph():
    graph = build_runtime_graph()
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},'
        '"reason":"capture"}],"final_answer":"captured hello"}'
    )

    final_state = graph.invoke(
        {
            "goal": "capture hello",
            "run_id": "direct-graph-run",
            "max_iterations": 1,
        },
        context={"provider": provider},
    )

    assert callable(getattr(graph, "invoke"))
    assert final_state["result"]["status"] == "done"
    assert final_state["result"]["runtime_engine"] == "langgraph"
    assert final_state["result"]["observations"][0]["output"] == {"text": "hello"}


def test_runtime_checkpointer_persists_only_durable_graph_state(tmp_path):
    checkpointer = InMemorySaver()
    provider = FakeLLMProvider('{"actions":[],"final_answer":"done"}')

    result = run_runtime_agent(
        "persist safe state sk-checkpoint-secret",
        provider=provider,
        run_id="durable-state-run",
        runtime_workspace_dir=str(tmp_path / "checkpoint-secret"),
        checkpointer=checkpointer,
    )

    checkpoints = list(
        checkpointer.list(
            {"configurable": {"thread_id": "durable-state-run"}},
        )
    )
    assert result["status"] == "done"
    assert checkpoints
    for checkpoint_tuple in checkpoints:
        channel_values = checkpoint_tuple.checkpoint["channel_values"]
        serialized = json.dumps(channel_values, default=str)
        assert "checkpoint-secret" not in serialized
        assert "sk-checkpoint-secret" not in serialized
        assert "FakeLLMProvider" not in serialized
        assert "cancellation_token" not in channel_values
        assert "event_sink" not in channel_values
        assert "provider" not in channel_values
        assert "tools" not in channel_values


def test_runtime_checkpointer_normalizes_nonserializable_tool_output_once():
    checkpointer = InMemorySaver()
    side_effects = []
    lock = threading.Lock()

    def run_custom_tool(_input):
        side_effects.append("executed")
        return {"lock": lock}

    tools = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom output",
            handler=run_custom_tool,
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"custom","input":{},'
        '"reason":"run"}],"final_answer":"done"}'
    )

    result = run_runtime_agent(
        "run custom tool",
        provider=provider,
        run_id="nonserializable-output-run",
        tools=tools,
        policy=RuntimePolicy(allowed_tools={"custom"}),
        checkpointer=checkpointer,
    )

    assert side_effects == ["executed"]
    assert result["status"] == "done"
    assert result["observations"][0]["output"] == {
        "lock": "[unsupported lock]"
    }
    for checkpoint_tuple in checkpointer.list(
        {"configurable": {"thread_id": "nonserializable-output-run"}},
    ):
        json.dumps(checkpoint_tuple.checkpoint["channel_values"])


def test_runtime_checkpointer_rejects_implicit_thread_reuse():
    checkpointer = InMemorySaver()
    provider = FakeLLMProvider('{"actions":[],"final_answer":"done"}')
    run_runtime_agent(
        "first run",
        provider=provider,
        run_id="reused-run-id",
        checkpointer=checkpointer,
    )

    with pytest.raises(ValueError, match="checkpoint thread already exists"):
        run_runtime_agent(
            "second run",
            provider=provider,
            run_id="reused-run-id",
            checkpointer=checkpointer,
        )


def test_runtime_graph_resumes_after_planner_without_repeating_provider_call():
    checkpointer = InMemorySaver()

    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def complete(self, _system, _user):
            self.calls += 1
            return '{"actions":[],"final_answer":"planned once"}'

    class CountingHook:
        def __init__(self):
            self.run_starts = 0

        def on_run_start(self, _context):
            self.run_starts += 1

    provider = CountingProvider()
    hook = CountingHook()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["planner"],
    )
    config = {"configurable": {"thread_id": "planner-resume-run"}}
    state = {
        "goal": "plan once",
        "run_id": "planner-resume-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {"goal": "plan once", "provider": provider, "hooks": [hook]}

    interrupted = graph.invoke(state, config=config, context=context)

    assert "result" not in interrupted
    assert graph.get_state(config).next == ("runtime_loop",)
    assert provider.calls == 1
    assert hook.run_starts == 1

    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert resumed["result"]["answer"] == "planned once"
    assert provider.calls == 1
    assert hook.run_starts == 1
    progress_types = [
        event["type"] for event in resumed["result"]["progress_events"]
    ]
    assert progress_types.count("planner_started") == 1
    assert progress_types.count("planner_completed") == 1


def test_planner_checkpoint_keeps_sensitive_input_out_of_state_without_corruption():
    executed_values = []
    tools = {
        "sensitive": RuntimeToolSpec(
            name="sensitive",
            description="consume sensitive input",
            handler=lambda payload: (
                executed_values.append(payload["api_key"])
                or {"accepted": True}
            ),
            input_schema={
                "type": "object",
                "required": ["api_key"],
                "properties": {"api_key": {"type": "string"}},
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"sensitive",'
        '"input":{"api_key":"checkpoint-secret"},"reason":"consume"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["planner"],
    )
    config = {"configurable": {"thread_id": "sensitive-plan-run"}}
    state = {
        "goal": "consume value",
        "run_id": "sensitive-plan-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "consume value",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"sensitive"}),
    }

    graph.invoke(state, config=config, context=context)

    for checkpoint_tuple in checkpointer.list(config):
        serialized = json.dumps(
            checkpoint_tuple.checkpoint["channel_values"],
            default=str,
        )
        assert "checkpoint-secret" not in serialized

    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert executed_values == ["checkpoint-secret"]
    assert context.get("planner_plan_cache") == {}
    assert context.get("prepared_action_cache") == {}
    assert context.get("executing_action_cache") == {}

    fresh_checkpointer = InMemorySaver()
    fresh_graph = build_runtime_graph(
        checkpointer=fresh_checkpointer,
        interrupt_after=["prepare_action"],
    )
    fresh_config = {
        "configurable": {"thread_id": "sensitive-action-prepare-fresh-run"}
    }
    fresh_state = {
        **state,
        "run_id": "sensitive-action-prepare-fresh-run",
    }
    fresh_context = {
        "goal": "consume value",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"sensitive"}),
    }
    fresh_graph.invoke(fresh_state, config=fresh_config, context=fresh_context)

    fresh_resumed = fresh_graph.invoke(
        None,
        config=fresh_config,
        context={
            "goal": "consume value",
            "provider": provider,
            "tools": tools,
            "policy": RuntimePolicy(allowed_tools={"sensitive"}),
        },
    )

    assert fresh_resumed["result"]["status"] == "failed"
    assert fresh_resumed["result"]["error_code"] == (
        "planner_checkpoint_sensitive_input"
    )
    assert executed_values == ["checkpoint-secret"]
    assert context.get("planner_plan_cache") == {}


def test_planner_checkpoint_refuses_sensitive_resume_without_original_plan_cache():
    executed_values = []
    tools = {
        "sensitive": RuntimeToolSpec(
            name="sensitive",
            description="consume sensitive input",
            handler=lambda payload: (
                executed_values.append(payload["api_key"])
                or {"accepted": True}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"sensitive",'
        '"input":{"api_key":"checkpoint-secret"},"reason":"consume"}]}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["planner"],
    )
    config = {"configurable": {"thread_id": "fresh-context-sensitive-run"}}
    state = {
        "goal": "consume value",
        "run_id": "fresh-context-sensitive-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    graph.invoke(
        state,
        config=config,
        context={
            "goal": "consume value",
            "provider": provider,
            "tools": tools,
            "policy": RuntimePolicy(allowed_tools={"sensitive"}),
        },
    )

    resumed = graph.invoke(
        None,
        config=config,
        context={
            "goal": "consume value",
            "provider": provider,
            "tools": tools,
            "policy": RuntimePolicy(allowed_tools={"sensitive"}),
        },
    )

    assert resumed["result"]["status"] == "failed"
    assert resumed["result"]["error_code"] == "planner_checkpoint_sensitive_input"
    assert executed_values == []


def test_runtime_rejects_invalid_iteration_budget_before_provider_or_hooks():
    calls = []

    class Provider:
        def complete(self, _system, _user):
            calls.append("provider")
            return '{"actions":[]}'

    class Hook:
        def on_run_start(self, _context):
            calls.append("hook")

    with pytest.raises(ValueError, match="max_iterations must be at least 1"):
        run_runtime_agent(
            "invalid budget",
            provider=Provider(),
            hooks=[Hook()],
            max_iterations=0,
        )

    assert calls == []


def test_single_action_resume_after_execute_checkpoint_does_not_replay_tool():
    executions = []
    tools = {
        "counter": RuntimeToolSpec(
            name="counter",
            description="count execution",
            handler=lambda payload: (
                executions.append(payload["value"])
                or {"count": len(executions)}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"counter",'
        '"input":{"value":"once"},"reason":"count"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["execute_action"],
    )
    config = {"configurable": {"thread_id": "action-completed-run"}}
    state = {
        "goal": "execute once",
        "run_id": "action-completed-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "execute once",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"counter"}),
    }

    graph.invoke(state, config=config, context=context)

    assert graph.get_state(config).next == ("runtime_loop",)
    assert executions == ["once"]

    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert executions == ["once"]


def test_single_action_same_context_resume_after_execution_marker_runs_once():
    executions = []
    tools = {
        "counter": RuntimeToolSpec(
            name="counter",
            description="count execution",
            handler=lambda payload: (
                executions.append(payload["value"])
                or {"count": len(executions)}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"counter",'
        '"input":{"value":"once"},"reason":"count"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["mark_action_executing"],
    )
    config = {"configurable": {"thread_id": "action-marked-run"}}
    state = {
        "goal": "execute once",
        "run_id": "action-marked-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "execute once",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"counter"}),
    }

    graph.invoke(state, config=config, context=context)

    assert graph.get_state(config).next == ("execute_action",)
    assert executions == []

    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert executions == ["once"]


def test_single_action_cancelled_after_execution_marker_does_not_run_tool():
    executions = []
    cancellation = RuntimeCancellationToken()
    tools = {
        "counter": RuntimeToolSpec(
            name="counter",
            description="count execution",
            handler=lambda payload: (
                executions.append(payload["value"])
                or {"count": len(executions)}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"counter",'
        '"input":{"value":"cancelled"},"reason":"count"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["mark_action_executing"],
    )
    config = {"configurable": {"thread_id": "action-cancelled-run"}}
    state = {
        "goal": "execute unless cancelled",
        "run_id": "action-cancelled-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "execute unless cancelled",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"counter"}),
        "cancellation_token": cancellation,
    }

    graph.invoke(state, config=config, context=context)
    cancellation.cancel("operator cancelled before execution")
    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "cancelled"
    assert resumed["result"]["error_code"] == "run_cancelled"
    assert executions == []
    assert context.get("planner_plan_cache") == {}
    assert context.get("prepared_action_cache") == {}
    assert context.get("executing_action_cache") == {}


def test_single_action_pending_steering_after_planner_replans_before_tool():
    executions = []
    steering = RuntimeSteeringBuffer()

    class SteeringProvider:
        def __init__(self):
            self.calls = []

        def complete(self, _system, user):
            self.calls.append(user)
            if len(self.calls) == 1:
                steering.submit("Do not run the tool; answer directly")
                return (
                    '{"actions":[{"id":"step-1","tool":"counter",'
                    '"input":{"value":"obsolete"},"reason":"count"}],'
                    '"final_answer":"old answer"}'
                )
            assert "Do not run the tool; answer directly" in user
            return '{"actions":[],"final_answer":"updated answer"}'

    result = run_runtime_agent(
        "draft an answer",
        provider=SteeringProvider(),
        steering_buffer=steering,
        tools={
            "counter": RuntimeToolSpec(
                name="counter",
                description="count execution",
                handler=lambda payload: executions.append(payload["value"]) or {},
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        },
        policy=RuntimePolicy(allowed_tools={"counter"}),
        max_iterations=1,
    )

    assert result["status"] == "done"
    assert result["answer"] == "updated answer"
    assert executions == []


def test_single_action_steered_after_execution_marker_does_not_run_tool():
    executions = []
    steering = RuntimeSteeringBuffer()

    class SteeringProvider:
        def __init__(self):
            self.calls = []

        def complete(self, _system, user):
            self.calls.append(user)
            if len(self.calls) == 1:
                return (
                    '{"actions":[{"id":"step-1","tool":"counter",'
                    '"input":{"value":"obsolete"},"reason":"count"}],'
                    '"final_answer":"old answer"}'
                )
            assert "Use the updated answer without running the tool" in user
            return '{"actions":[],"final_answer":"updated answer"}'

    provider = SteeringProvider()
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["mark_action_executing"],
    )
    config = {"configurable": {"thread_id": "action-steered-run"}}
    state = {
        "goal": "draft an answer",
        "run_id": "action-steered-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "draft an answer",
        "provider": provider,
        "tools": {
            "counter": RuntimeToolSpec(
                name="counter",
                description="count execution",
                handler=lambda payload: executions.append(payload["value"]) or {},
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        },
        "policy": RuntimePolicy(allowed_tools={"counter"}),
        "steering_buffer": steering,
    }

    graph.invoke(state, config=config, context=context)
    steering.submit("Use the updated answer without running the tool")
    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert resumed["result"]["answer"] == "updated answer"
    assert executions == []
    assert context.get("planner_plan_cache") == {}
    assert context.get("prepared_action_cache") == {}
    assert context.get("executing_action_cache") == {}


def test_single_action_steering_during_tool_preserves_observation_for_replan():
    steering = RuntimeSteeringBuffer()
    executions = []

    class SteeringProvider:
        def __init__(self):
            self.calls = []

        def complete(self, _system, user):
            self.calls.append(user)
            if len(self.calls) == 1:
                return (
                    '{"actions":[{"id":"step-1","tool":"counter",'
                    '"input":{"value":"executed"},"reason":"count"}],'
                    '"final_answer":"old answer"}'
                )
            assert "Use the completed tool result" in user
            assert '"count": 1' in user
            return '{"actions":[],"final_answer":"updated answer"}'

    def execute(payload):
        executions.append(payload["value"])
        steering.submit("Use the completed tool result")
        return {"count": len(executions)}

    result = run_runtime_agent(
        "run and summarize",
        provider=SteeringProvider(),
        steering_buffer=steering,
        tools={
            "counter": RuntimeToolSpec(
                name="counter",
                description="count execution",
                handler=execute,
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        },
        policy=RuntimePolicy(allowed_tools={"counter"}),
        max_iterations=1,
    )

    assert result["status"] == "done"
    assert result["answer"] == "updated answer"
    assert result["observations"][0]["output"] == {"count": 1}
    assert executions == ["executed"]


def test_single_action_cancellation_during_tool_preserves_observation():
    cancellation = RuntimeCancellationToken()
    executions = []

    def execute(payload):
        executions.append(payload["value"])
        cancellation.cancel("operator cancelled during execution")
        return {"count": len(executions)}

    result = run_runtime_agent(
        "run unless cancelled",
        provider=FakeLLMProvider(
            '{"actions":[{"id":"step-1","tool":"counter",'
            '"input":{"value":"executed"},"reason":"count"}],'
            '"final_answer":"done"}'
        ),
        cancellation_token=cancellation,
        tools={
            "counter": RuntimeToolSpec(
                name="counter",
                description="count execution",
                handler=execute,
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        },
        policy=RuntimePolicy(allowed_tools={"counter"}),
        max_iterations=1,
    )

    assert result["status"] == "cancelled"
    assert result["error_code"] == "run_cancelled"
    assert result["observations"][0]["output"] == {"count": 1}
    assert executions == ["executed"]


def test_single_action_fresh_context_after_execution_marker_is_uncertain():
    executions = []
    tools = {
        "counter": RuntimeToolSpec(
            name="counter",
            description="count execution",
            handler=lambda payload: (
                executions.append(payload["value"])
                or {"count": len(executions)}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"counter",'
        '"input":{"value":"once"},"reason":"count"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["mark_action_executing"],
    )
    config = {"configurable": {"thread_id": "action-uncertain-run"}}
    state = {
        "goal": "execute once",
        "run_id": "action-uncertain-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    graph.invoke(
        state,
        config=config,
        context={
            "goal": "execute once",
            "provider": provider,
            "tools": tools,
            "policy": RuntimePolicy(allowed_tools={"counter"}),
        },
    )

    resumed = graph.invoke(
        None,
        config=config,
        context={
            "goal": "execute once",
            "provider": provider,
            "tools": tools,
            "policy": RuntimePolicy(allowed_tools={"counter"}),
        },
    )

    assert resumed["result"]["status"] == "failed"
    assert resumed["result"]["error_code"] == "approval_execution_interrupted"
    assert resumed["result"]["events"][-1]["node"] == "executor"
    assert resumed["result"]["events"][-1]["error_code"] == (
        "approval_execution_interrupted"
    )
    assert resumed["result"]["progress_events"][-2]["type"] == "tool_completed"
    assert resumed["result"]["progress_events"][-2]["error_code"] == (
        "approval_execution_interrupted"
    )
    assert executions == []


def test_sensitive_single_action_prepare_checkpoint_is_redacted_and_resumable():
    executed_values = []
    tools = {
        "sensitive": RuntimeToolSpec(
            name="sensitive",
            description="consume sensitive input",
            handler=lambda payload: (
                executed_values.append(payload["api_key"])
                or {"accepted": True}
            ),
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
    }
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"sensitive",'
        '"input":{"api_key":"checkpoint-secret"},"reason":"consume"}],'
        '"final_answer":"done"}'
    )
    checkpointer = InMemorySaver()
    graph = build_runtime_graph(
        checkpointer=checkpointer,
        interrupt_after=["prepare_action"],
    )
    config = {"configurable": {"thread_id": "sensitive-action-prepare-run"}}
    state = {
        "goal": "consume value",
        "run_id": "sensitive-action-prepare-run",
        "max_iterations": 1,
        "approved_action_ids": [],
        "metadata": {},
        "tags": [],
    }
    context = {
        "goal": "consume value",
        "provider": provider,
        "tools": tools,
        "policy": RuntimePolicy(allowed_tools={"sensitive"}),
    }

    graph.invoke(state, config=config, context=context)

    assert graph.get_state(config).next == ("mark_action_executing",)
    for checkpoint_tuple in checkpointer.list(config):
        serialized = json.dumps(
            checkpoint_tuple.checkpoint["channel_values"],
            default=str,
        )
        assert "checkpoint-secret" not in serialized

    resumed = graph.invoke(None, config=config, context=context)

    assert resumed["result"]["status"] == "done"
    assert executed_values == ["checkpoint-secret"]


def test_runtime_steering_replans_with_latest_user_instruction():
    steering = RuntimeSteeringBuffer()

    class SteeringProvider:
        def __init__(self):
            self.calls = []

        def complete(self, _system, user):
            self.calls.append(user)
            if len(self.calls) == 1:
                steering.submit("Use the updated concise answer")
                return '{"actions":[],"final_answer":"old answer"}'
            assert "Additional user instruction" in user
            assert "Use the updated concise answer" in user
            return '{"actions":[],"final_answer":"updated answer"}'

    provider = SteeringProvider()
    result = run_runtime_agent(
        "draft an answer",
        provider=provider,
        steering_buffer=steering,
        max_iterations=1,
    )

    assert result["status"] == "done"
    assert result["answer"] == "updated answer"
    assert result["goal"] == "draft an answer"
    assert result["iteration_count"] == "2"
    assert result["steering_applied_count"] == "1"
    assert result["steering_iteration_budget_added"] == "1"
    assert any(
        event.get("type") == "steering_applied"
        for event in result["progress_events"]
    )


def test_runtime_steering_buffer_is_latest_wins():
    steering = RuntimeSteeringBuffer()

    assert steering.submit("first") == {"revision": "1", "replaced": "false"}
    assert steering.submit("second") == {"revision": "2", "replaced": "true"}
    assert steering.pending() is True
    assert steering.consume() == ("second", "2")
    assert steering.consume() == ("", "2")
    assert steering.close() == ("", "2")
    with pytest.raises(RuntimeError, match="no longer accepting"):
        steering.submit("third")


def test_runtime_topology_exposes_production_graph_phases():
    assert runtime_topology() == {
        "runtime_engine": "langgraph",
        "entry_point": "prepare",
        "terminal": "END",
        "nodes": [
            "prepare",
            "planner",
            "prepare_action",
            "mark_action_executing",
            "execute_action",
            "runtime_loop",
            "finalize",
        ],
        "edges": [
            "prepare -> planner",
            "planner -> prepare_action | runtime_loop",
            "prepare_action -> mark_action_executing | runtime_loop",
            "mark_action_executing -> execute_action | runtime_loop",
            "execute_action -> runtime_loop",
            "runtime_loop -> finalize",
            "finalize -> END",
        ],
        "loop": (
            "planner checkpoints the first plan; directly allowed single actions "
            "use action checkpoints; runtime_loop handles remaining execution and "
            "replanning"
        ),
        "runtime_loop_nodes": [
            "planner",
            "plan_parser",
            "policy",
            "executor",
            "observation",
            "replan_or_finish",
        ],
        "execution_flow": [
            "cli_goal_input",
            "provider_and_memory_context",
            "langgraph_prepare",
            "langgraph_planner",
            "langgraph_prepare_action",
            "policy",
            "langgraph_mark_action_executing",
            "langgraph_execute_action",
            "executor",
            "observation",
            "replan_or_finish",
            "langgraph_finalize",
            "cli_render",
        ],
    }


def test_runtime_topology_explains_user_goal_execution_flow():
    topology = runtime_topology()

    assert topology["execution_flow"] == [
        "cli_goal_input",
        "provider_and_memory_context",
        "langgraph_prepare",
        "langgraph_planner",
        "langgraph_prepare_action",
        "policy",
        "langgraph_mark_action_executing",
        "langgraph_execute_action",
        "executor",
        "observation",
        "replan_or_finish",
        "langgraph_finalize",
        "cli_render",
    ]
    assert topology["runtime_loop_nodes"] == [
        "planner",
        "plan_parser",
        "policy",
        "executor",
        "observation",
        "replan_or_finish",
    ]


def test_runtime_agent_result_includes_graph_phase_timings():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},'
        '"reason":"capture"}],"final_answer":"captured hello"}'
    )

    result = run_runtime_agent("capture hello", provider=provider)

    assert [phase["node"] for phase in result["graph_phases"]] == [
        "prepare",
        "planner",
        "prepare_action",
        "mark_action_executing",
        "execute_action",
        "runtime_loop",
        "finalize",
    ]
    for phase in result["graph_phases"]:
        assert phase["status"] == "ok"
        assert phase["started_at"]
        assert phase["completed_at"]
        assert float(phase["duration_seconds"]) >= 0
        assert phase["duration_seconds"].count(".") == 1
        assert len(phase["duration_seconds"].split(".")[1]) == 4


def test_runtime_agent_runs_fake_llm_plan_through_policy_and_tools():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},'
        '"reason":"capture"}],"final_answer":"captured hello"}'
    )

    result = run_runtime_agent("capture hello", provider=provider)

    assert result["status"] == "done"
    assert result["runtime_engine"] == "langgraph"
    assert result["trace_type"] == "codex_runtime"
    assert result["goal"] == "capture hello"
    assert result["plan"]["actions"][0]["tool"] == "note"
    assert result["observations"][0]["status"] == "ok"
    assert result["observations"][0]["output"] == {"text": "hello"}
    assert result["steps"] == []
    assert result["events"][0]["node"] == "planner"
    assert result["events"][1]["node"] == "policy"
    assert result["events"][2]["node"] == "executor"


def test_runtime_agent_result_includes_run_duration_seconds():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},"reason":"capture"}]}'
    )

    result = run_runtime_agent("capture hello", provider=provider)

    assert float(result["duration_seconds"]) >= 0
    assert result["duration_seconds"].count(".") == 1
    assert len(result["duration_seconds"].split(".")[1]) == 4


def test_runtime_agent_result_includes_iteration_budget_metadata():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"hello"},"reason":"capture"}]}'
            ),
            '{"actions":[],"final_answer":"ok"}',
        ]
    )

    result = run_runtime_agent("capture then finish", provider=provider, max_iterations=3)

    assert result["iteration_count"] == "2"
    assert result["max_iterations"] == "3"
    assert result["iteration_budget_remaining"] == "1"


def test_runtime_agent_result_includes_run_metadata_and_tags():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},"reason":"capture"}]}'
    )

    result = run_runtime_agent(
        "capture hello",
        provider=provider,
        metadata={"workflow": "launch", "ticket": "REL-123"},
        tags=["ops", "release"],
    )

    assert result["metadata"] == {"ticket": "REL-123", "workflow": "launch"}
    assert result["tags"] == ["ops", "release"]


def test_runtime_agent_rejects_secret_like_metadata_values():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')
    api_key = "sk-" + "metadata-redaction-value"

    with pytest.raises(ValueError, match="metadata values must not contain secret-like values"):
        run_runtime_agent(
            "capture metadata",
            provider=provider,
            metadata={"ticket": api_key},
        )


def test_runtime_agent_result_describes_prompt_observation_compaction():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    result = run_runtime_agent("inspect prompt compaction", provider=provider)

    assert result["prompt_observation_compaction"] == {
        "strategy": "runtime_context_manager",
        "artifact_content_omitted": True,
        "max_string_chars": "500",
        "long_string_shape": "text_prefix/original_chars/truncated_chars",
        "truncated_string_count": "0",
        "truncated_chars": "0",
        "omitted_artifact_content_count": "0",
    }


def test_runtime_agent_system_prompt_declares_runtime_identity_boundary():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("inspect identity boundary", provider=provider)

    system_prompt = provider.calls[0]["system"]
    assert "kagent" in system_prompt
    assert "do not expose provider details" in system_prompt
    assert "underlying model provider" in system_prompt
    assert "Do not compare kagent to another assistant" in system_prompt


def test_runtime_agent_executor_event_includes_tool_timing_metadata():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},"reason":"capture"}]}'
    )

    result = run_runtime_agent("capture hello", provider=provider)

    observation = result["observations"][0]
    executor_event = result["events"][2]
    assert observation["started_at"].endswith("+00:00")
    assert observation["completed_at"].endswith("+00:00")
    assert float(observation["duration_seconds"]) >= 0
    assert executor_event["duration_seconds"] == observation["duration_seconds"]
    assert executor_event["started_at"] == observation["started_at"]
    assert executor_event["completed_at"] == observation["completed_at"]


def test_runtime_agent_events_include_dependency_status_metadata():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"},'
        '{"id":"step-2","tool":"note","input":{"text":"done"},'
        '"reason":"persist","depends_on":["step-1"]}'
        "]}"
    )

    result = run_runtime_agent("normalize then persist", provider=provider)

    dependent_policy_event = result["events"][3]
    dependent_executor_event = result["events"][4]
    assert dependent_policy_event["node"] == "policy"
    assert dependent_policy_event["action_id"] == "step-2"
    assert dependent_policy_event["depends_on"] == ["step-1"]
    assert dependent_policy_event["dependency_statuses"] == {"step-1": "ok"}
    assert dependent_executor_event["node"] == "executor"
    assert dependent_executor_event["action_id"] == "step-2"
    assert dependent_executor_event["depends_on"] == ["step-1"]
    assert dependent_executor_event["dependency_statuses"] == {"step-1": "ok"}


def test_runtime_agent_resolves_declared_dependency_output_into_tool_input():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"},'
        '{"id":"step-2","tool":"note",'
        '"input":{"text":{"$from_action":"step-1","pointer":"/text"}},'
        '"reason":"reuse","depends_on":["step-1"]}'
        "]}"
    )

    result = run_runtime_agent("capture then reuse", provider=provider)

    assert result["observations"][1]["status"] == "ok"
    assert result["observations"][1]["output"] == {"text": "hello"}


def test_runtime_agent_stops_when_dependency_reference_is_missing():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"},'
        '{"id":"step-2","tool":"note",'
        '"input":{"text":{"$from_action":"step-1","pointer":"/missing"}},'
        '"reason":"reuse","depends_on":["step-1"]}'
        "]}"
    )

    result = run_runtime_agent(
        "capture then reuse",
        provider=provider,
        max_iterations=1,
    )

    assert result["status"] == "failed"
    assert result["observations"][1]["error_code"] == "dependency_resolution_failed"
    assert "pointer does not exist" in result["observations"][1]["error"]


def test_runtime_agent_rejects_undeclared_dependency_reference_before_execution():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"side effect"},"reason":"capture"},'
        '{"id":"step-2","tool":"note",'
        '"input":{"text":{"$from_action":"missing","pointer":"/text"}},'
        '"reason":"reuse","depends_on":["step-1"]}'
        "]}"
    )

    result = run_runtime_agent(
        "reject invalid binding",
        provider=provider,
        max_iterations=1,
    )

    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_plan"
    assert [observation["tool"] for observation in result["observations"]] == [
        "planner"
    ]


def test_runtime_agent_persists_resolved_dependency_input_for_approval_resume():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"https://example.com"},"reason":"capture"},'
        '{"id":"step-2","tool":"http_request",'
        '"input":{"url":{"$from_action":"step-1","pointer":"/text"}},'
        '"reason":"fetch","depends_on":["step-1"]}'
        "]}"
    )

    result = run_runtime_agent("capture then fetch", provider=provider)

    assert result["status"] == "requires_approval"
    assert result["plan"]["actions"][1]["input"] == {
        "url": "https://example.com"
    }
    assert result["pending_approval"]["input"] == {"url": "https://example.com"}
    assert build_resumable_plan(result["plan"], result["pending_approval"]) == {
        "actions": [
            {
                "id": "step-2",
                "tool": "http_request",
                "input": {"url": "https://example.com"},
                "reason": "fetch",
            }
        ]
    }


def test_runtime_agent_materializes_completed_dependencies_in_actions_after_approval():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"https://example.com"},"reason":"capture"},'
        '{"id":"step-2","tool":"http_request",'
        '"input":{"url":{"$from_action":"step-1","pointer":"/text"}},'
        '"reason":"fetch","depends_on":["step-1"]},'
        '{"id":"step-3","tool":"note",'
        '"input":{"text":{"$from_action":"step-1","pointer":"/text"}},'
        '"reason":"reuse","depends_on":["step-1","step-2"]}'
        "]}"
    )

    result = run_runtime_agent("capture, fetch, then reuse", provider=provider)
    resumed = build_resumable_plan(result["plan"], result["pending_approval"])

    assert resumed is not None
    assert resumed["actions"][1] == {
        "id": "step-3",
        "tool": "note",
        "input": {"text": "https://example.com"},
        "reason": "reuse",
        "depends_on": ["step-2"],
    }


def test_runtime_agent_fails_cleanly_when_later_approval_binding_is_missing():
    provider = FakeLLMProvider(
        '{"actions":['
        '{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"},'
        '{"id":"step-2","tool":"http_request",'
        '"input":{"url":"https://example.com"},'
        '"reason":"fetch","depends_on":["step-1"]},'
        '{"id":"step-3","tool":"note",'
        '"input":{"text":{"$from_action":"step-1","pointer":"/missing"}},'
        '"reason":"reuse","depends_on":["step-1","step-2"]}'
        "]}"
    )

    result = run_runtime_agent("capture, fetch, then reuse", provider=provider)

    assert result["status"] == "failed"
    assert result["error_code"] == "dependency_resolution_failed"
    assert "pointer does not exist" in result["error"]
    assert "pending_approval" not in result


def test_runtime_agent_planner_and_policy_events_include_timing_metadata():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note","input":{"text":"hello"},"reason":"capture"}]}'
    )

    result = run_runtime_agent("capture hello", provider=provider)

    planner_event = result["events"][0]
    policy_event = result["events"][1]
    for event in [planner_event, policy_event]:
        assert event["started_at"].endswith("+00:00")
        assert event["completed_at"].endswith("+00:00")
        assert float(event["duration_seconds"]) >= 0
        assert event["duration_seconds"].count(".") == 1
        assert len(event["duration_seconds"].split(".")[1]) == 4


def test_runtime_agent_reports_policy_denial_as_requires_approval():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"http_request","input":{"url":"https://example.com"},"reason":"fetch"}]}'
    )

    result = run_runtime_agent("fetch site", provider=provider)

    assert result["status"] == "requires_approval"
    assert result["observations"][0]["status"] == "requires_approval"
    assert result["observations"][0]["error_code"] == "tool_not_allowed"
    assert result["observations"][0]["started_at"].endswith("+00:00")
    assert result["observations"][0]["completed_at"].endswith("+00:00")
    assert float(result["observations"][0]["duration_seconds"]) >= 0
    assert result["pending_approval"]["id"] == "step-1"
    assert result["pending_approval"]["tool"] == "http_request"
    assert result["events"][1]["started_at"].endswith("+00:00")
    assert result["events"][1]["completed_at"].endswith("+00:00")
    assert float(result["events"][1]["duration_seconds"]) >= 0


def test_runtime_agent_redacts_secret_like_urls_in_result_payload():
    provider = FakeLLMProvider(
        json.dumps(
            {
                "actions": [
                    {
                        "id": "step-1",
                        "tool": "http_request",
                        "input": {
                            "url": (
                                "https://example.com/data?"
                                "api_key=runtime-result-token&safe=1"
                                "&credential=bearer-runtime-query"
                                "#token=runtime-fragment-token"
                            )
                        },
                        "reason": "fetch gated URL",
                    }
                ]
            }
        )
    )

    result = run_runtime_agent("fetch gated URL", provider=provider)

    serialized = json.dumps(result, sort_keys=True)
    assert result["status"] == "requires_approval"
    assert "runtime-result-token" not in serialized
    assert "bearer-runtime-query" not in serialized
    assert "runtime-fragment-token" not in serialized
    assert (
        result["pending_approval"]["input"]["url"]
        == "https://example.com/data?api_key=[REDACTED]&safe=1"
        "&credential=[REDACTED]#token=[REDACTED]"
    )
    assert result["plan"]["actions"][0]["input"]["url"] == result["pending_approval"][
        "input"
    ]["url"]
    assert result["plans"][0]["actions"][0]["input"]["url"] == result[
        "pending_approval"
    ]["input"]["url"]


def test_runtime_agent_redacts_secret_like_plain_strings_in_result_payload():
    api_key = "s" + "k-runtime-plain-secret"
    provider = FakeLLMProvider(
        json.dumps(
            {
                "actions": [
                    {
                        "id": "step-1",
                        "tool": "note",
                        "input": {
                            "text": f"provider key {api_key} and Bearer runtime-token"
                        },
                        "reason": "capture sensitive text",
                    }
                ],
                "final_answer": "captured sensitive text",
            }
        )
    )

    result = run_runtime_agent("capture sensitive text", provider=provider)
    serialized = json.dumps(result, sort_keys=True)

    assert result["status"] == "done"
    assert api_key not in serialized
    assert "runtime-token" not in serialized
    assert "[REDACTED]" in serialized


def test_runtime_agent_redacts_shell_command_output_and_command_text():
    api_key = "s" + "k-runtime-shell-secret"
    command = (
        f"{shlex.quote(sys.executable)} -c "
        f"'import sys; print(\"{api_key}\"); print(\"Bearer runtime-token\", file=sys.stderr)'"
    )
    provider = FakeLLMProvider(
        json.dumps(
            {
                "actions": [
                    {
                        "id": "step-1",
                        "tool": "shell_command",
                        "input": {"command": command},
                        "reason": "capture shell output",
                    }
                ],
                "final_answer": "captured shell output",
            }
        )
    )

    result = run_runtime_agent(
        "capture shell output",
        provider=provider,
        policy=RuntimePolicy(allowed_tools={"shell_command"}),
    )
    serialized = json.dumps(result, sort_keys=True)

    assert result["status"] == "done"
    assert api_key not in serialized
    assert "runtime-token" not in serialized
    assert "[REDACTED]" in serialized


def test_runtime_agent_can_execute_action_after_explicit_approval():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"transform_text",'
        '"input":{"text":"hello","mode":"uppercase"},"reason":"normalize"}],'
        '"final_answer":"normalized"}'
    )

    result = run_runtime_agent(
        "normalize hello",
        provider=provider,
        policy=RuntimePolicy(allowed_tools={"note"}),
        approved_action_ids={"step-1"},
    )

    assert result["status"] == "done"
    assert result["approved_action_ids"] == ["step-1"]
    assert result["approved_action_count"] == "1"
    assert result["observations"][0]["status"] == "ok"
    assert result["observations"][0]["output"] == {"text": "HELLO"}
    assert result["events"][1]["status"] == "approved"


def test_runtime_agent_summarizes_approved_action_without_remaining_iteration():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"transform_text",'
                '"input":{"text":"hello","mode":"uppercase"},'
                '"reason":"normalize"}]}'
            ),
            '{"actions":[],"final_answer":"已将 hello 转换为 HELLO。"}',
        ]
    )

    result = run_runtime_agent(
        "normalize hello",
        provider=provider,
        max_iterations=1,
        policy=RuntimePolicy(allowed_tools={"note"}),
        approved_action_ids={"step-1"},
    )

    assert result["status"] == "done"
    assert result["answer"] == "已将 hello 转换为 HELLO。"
    assert result["observations"][0]["output"] == {"text": "HELLO"}
    assert len(provider.calls) == 2


def test_runtime_agent_reports_only_consumed_approved_action_ids():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"}],'
        '"final_answer":"captured hello"}'
    )

    result = run_runtime_agent(
        "capture hello",
        provider=provider,
        approved_action_ids={"missing-step"},
    )

    assert result["status"] == "done"
    assert result["approved_action_ids"] == []
    assert result["approved_action_count"] == "0"
    assert result["events"][1]["status"] == "allowed"


def test_runtime_agent_executes_http_request_after_explicit_approval(monkeypatch):
    class FakeHeaders:
        def get(self, name, default=""):
            if name == "Content-Type":
                return "text/plain"
            return default

    class FakeResponse:
        status = 200
        headers = FakeHeaders()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, _size):
            return b"hello-approved-http"

    class FakeNoRedirectOpener:
        def open(self, _request, *, timeout):
            assert timeout > 0
            return FakeResponse()

    monkeypatch.setattr(
        runtime_tools.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (
                runtime_tools.socket.AF_INET,
                runtime_tools.socket.SOCK_STREAM,
                6,
                "",
                ("93.184.216.34", 443),
            )
        ],
    )
    monkeypatch.setattr(
        runtime_tools.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            runtime_tools.urllib.error.URLError("unexpected redirect follow")
        ),
    )
    monkeypatch.setattr(
        runtime_tools.urllib.request,
        "build_opener",
        lambda *_handlers: FakeNoRedirectOpener(),
    )
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"http_request",'
        '"input":{"url":"https://example.com/hello"},"reason":"fetch"}],'
        '"final_answer":"fetched hello"}'
    )

    result = run_runtime_agent(
        "fetch approved test endpoint",
        provider=provider,
        approved_action_ids={"step-1"},
    )

    assert result["status"] == "done"
    assert result["events"][1]["status"] == "approved"
    assert result["observations"][0]["status"] == "ok"
    assert result["observations"][0]["tool"] == "http_request"
    assert result["observations"][0]["output"]["status_code"] == 200
    assert result["observations"][0]["output"]["body_text"] == "hello-approved-http"


def test_runtime_agent_requires_approval_before_opening_url():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"open-github","tool":"open_url",'
        '"input":{"url":"https://github.com"},"reason":"open requested page"}]}'
    )

    result = run_runtime_agent("帮我打开 github", provider=provider)

    assert result["status"] == "requires_approval"
    assert result["pending_approval"] == {
        "id": "open-github",
        "tool": "open_url",
        "input": {"url": "https://github.com"},
        "reason": "open requested page",
    }
    assert result["observations"][0]["status"] == "requires_approval"
    assert result["observations"][0]["error"] == "tool execution requires approval"


def test_runtime_agent_requires_approval_before_opening_app():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"open-qq","tool":"open_app",'
        '"input":{"application":"QQ"},"reason":"open requested app"}]}'
    )

    result = run_runtime_agent("帮我打开 QQ", provider=provider)

    assert result["status"] == "requires_approval"
    assert result["pending_approval"] == {
        "id": "open-qq",
        "tool": "open_app",
        "input": {"application": "QQ"},
        "reason": "open requested app",
    }
    assert result["observations"][0]["status"] == "requires_approval"


def test_runtime_agent_reports_invalid_llm_plan_as_failed():
    provider = FakeLLMProvider("not-json")

    result = run_runtime_agent("capture hello", provider=provider)

    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_plan"
    assert result["events"][0]["node"] == "planner"
    assert result["events"][0]["started_at"].endswith("+00:00")
    assert result["events"][0]["completed_at"].endswith("+00:00")
    assert float(result["events"][0]["duration_seconds"]) >= 0
    assert float(result["duration_seconds"]) >= 0


def test_runtime_agent_reports_provider_request_failure_separately_from_invalid_plan():
    class FailingProvider:
        def complete(self, _system, _user):
            raise RuntimeError(
                "llm provider request failed: http_status=400 "
                'body={"error":"Model unloaded."}'
            )

    result = run_runtime_agent("capture hello", provider=FailingProvider())

    assert result["status"] == "failed"
    assert result["error_code"] == "llm_provider_error"
    assert result["observations"][0]["tool"] == "planner"
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "llm_provider_error"
    assert result["progress_events"][1]["type"] == "planner_failed"
    assert result["progress_events"][1]["error_code"] == "llm_provider_error"


def test_runtime_agent_includes_provider_request_diagnostics_when_available():
    class DiagnosticProvider:
        def complete(self, _system, _user):
            return '{"actions":[],"final_answer":"ok"}'

        def request_diagnostics(self):
            return {
                "attempt_count": "2",
                "retry_count": "1",
                "status": "ok",
                "stream": "false",
                "duration_seconds": "0.1234",
                "retryable_reason": "model_unloaded",
                "api_key": "secret",
            }

    result = run_runtime_agent("capture hello", provider=DiagnosticProvider())

    assert result["status"] == "done"
    assert result["llm_provider_request"] == {
        "attempt_count": "2",
        "retry_count": "1",
        "status": "ok",
        "stream": "false",
        "duration_seconds": "0.1234",
        "retryable_reason": "model_unloaded",
    }


def test_runtime_agent_includes_tool_input_and_output_schemas_in_planner_prompt():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("inspect tools", provider=provider)

    assert "Available tools" in provider.calls[0]["user"]
    assert '"approval_required_by_default"' in provider.calls[0]["user"]
    assert '"input_schema"' in provider.calls[0]["user"]
    assert '"output_schema"' in provider.calls[0]["user"]
    assert '"approval_required_by_default": "true"' in provider.calls[0]["user"]
    assert '"required": ["text", "mode"]' in provider.calls[0]["user"]
    assert '"required": ["text"]' in provider.calls[0]["user"]
    assert '"score_percent"' in provider.calls[0]["user"]
    assert '"enum": ["uppercase", "lowercase", "reverse", "trim"]' in provider.calls[0]["user"]


def test_runtime_agent_system_prompt_includes_plan_limits():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("inspect plan limits", provider=provider)

    system_prompt = provider.calls[0]["system"]
    assert f"at most {MAX_PLAN_ACTIONS}" in system_prompt
    assert f"reason at most {MAX_ACTION_REASON_CHARS}" in system_prompt
    assert f"final_answer at most {MAX_PLAN_FINAL_ANSWER_CHARS}" in system_prompt
    assert "depends_on" in system_prompt
    assert "prior action IDs" in system_prompt
    assert 'return {"actions":[]}' not in system_prompt
    assert 'return {"actions":[],"final_answer":"..."}' in system_prompt


def test_runtime_agent_system_prompt_distinguishes_open_url_from_http_request():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("打开 github", provider=provider)

    system_prompt = provider.calls[0]["system"]
    assert "open_url" in system_prompt
    assert "http_request" in system_prompt
    assert "open a browser" in system_prompt


def test_runtime_agent_prompts_file_observation_before_file_changes():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("update plan.md", provider=provider)

    system_prompt = provider.calls[0]["system"]
    user_prompt = provider.calls[0]["user"]
    assert "read_file" in system_prompt
    assert "list_files" in system_prompt
    assert "before changing workspace files" in system_prompt
    assert '"name": "read_file"' in user_prompt
    assert '"name": "list_files"' in user_prompt


def test_runtime_agent_prompts_workspace_diff_for_asset_change_review():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"ok"}')

    run_runtime_agent("review the latest policy workspace change", provider=provider)

    system_prompt = provider.calls[0]["system"]
    user_prompt = provider.calls[0]["user"]
    assert "workspace_diff" in system_prompt
    assert "reviewing virtual workspace changes" in system_prompt
    assert '"name": "workspace_diff"' in user_prompt


class SequentialLLMProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, system, user):
        self.calls.append({"system": system, "user": user})
        return self.responses.pop(0)


def test_runtime_agent_can_replan_from_previous_observations():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"transform_text",'
                '"input":{"text":"hello","mode":"uppercase"},'
                '"reason":"normalize"}]}'
            ),
            (
                '{"actions":[{"id":"step-2","tool":"note",'
                '"input":{"text":"HELLO"},"reason":"persist"}],'
                '"final_answer":"persisted HELLO"}'
            ),
            '{"actions":[],"final_answer":"persisted HELLO"}',
        ]
    )

    result = run_runtime_agent("normalize then persist", provider=provider, max_iterations=2)

    assert result["status"] == "done"
    assert len(provider.calls) == 3
    assert "Previous observations" in provider.calls[1]["user"]
    assert "HELLO" in provider.calls[1]["user"]
    assert len(result["plans"]) == 2
    assert result["plan"]["actions"][0]["id"] == "step-2"
    assert result["observations"][0]["output"] == {"text": "HELLO"}
    assert result["observations"][1]["output"] == {"text": "HELLO"}
    assert result["events"][0]["iteration"] == "1"
    assert result["events"][3]["iteration"] == "2"


def test_runtime_agent_can_replan_after_tool_input_failure():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"transform_text",'
                '"input":{"text":" hello ","mode":"strip"},'
                '"reason":"normalize"}]}'
            ),
            (
                '{"actions":[{"id":"step-2","tool":"transform_text",'
                '"input":{"text":" hello ","mode":"trim"},'
                '"reason":"retry with valid mode"}],'
                '"final_answer":"trimmed"}'
            ),
            '{"actions":[],"final_answer":"trimmed"}',
        ]
    )

    result = run_runtime_agent("trim hello", provider=provider, max_iterations=2)

    assert result["status"] == "done"
    assert len(provider.calls) == 3
    assert "invalid_tool_input" in provider.calls[1]["user"]
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "invalid_tool_input"
    assert result["observations"][1]["status"] == "ok"
    assert result["observations"][1]["output"] == {"text": "hello"}
    assert result["plan"]["actions"][0]["id"] == "step-2"
    assert result["answer"] == "trimmed"


def test_runtime_agent_can_replan_after_tool_output_failure():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"bad_output",'
                '"input":{"text":"hello"},"reason":"produce"}]}'
            ),
            (
                '{"actions":[{"id":"step-2","tool":"note",'
                '"input":{"text":"fallback"},"reason":"recover"}],'
                '"final_answer":"recovered"}'
            ),
            '{"actions":[],"final_answer":"recovered"}',
        ]
    )
    tools = default_runtime_tools()
    tools["bad_output"] = RuntimeToolSpec(
        name="bad_output",
        description="returns the wrong output shape",
        handler=lambda input_payload: {"unexpected": input_payload["text"]},
        input_schema={
            "type": "object",
            "required": ["text"],
            "properties": {"text": {"type": "string"}},
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["text"],
            "properties": {"text": {"type": "string"}},
            "additionalProperties": False,
        },
    )

    result = run_runtime_agent(
        "recover from bad tool output",
        provider=provider,
        max_iterations=2,
        policy=RuntimePolicy(allowed_tools=set(tools)),
        tools=tools,
    )

    assert result["status"] == "done"
    assert len(provider.calls) == 3
    assert "invalid_tool_output" in provider.calls[1]["user"]
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "invalid_tool_output"
    assert result["observations"][1]["status"] == "ok"
    assert result["observations"][1]["output"] == {"text": "fallback"}
    assert result["answer"] == "recovered"


def test_runtime_agent_rejects_final_answer_after_unresolved_tool_failure():
    large_content = "launch-secret-detail-" * 200
    provider = SequentialLLMProvider(
        [
            json.dumps(
                {
                    "actions": [
                        {
                            "id": "step-1",
                            "tool": "artifact",
                            "input": {
                                "title": "Launch report",
                                "kind": "report",
                                "content": large_content,
                                "format": "markdown",
                            },
                        },
                        {
                            "id": "step-2",
                            "tool": "transform_text",
                            "input": {"text": " hello ", "mode": "strip"},
                            "reason": "force replan",
                        },
                    ]
                }
            ),
            '{"actions":[],"final_answer":"reviewed"}',
        ]
    )

    result = run_runtime_agent("write report then recover", provider=provider, max_iterations=2)

    replan_prompt = provider.calls[1]["user"]
    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_tool_input"
    assert "answer" not in result
    assert result["final_answer_guardrail"] == {
        "applied": "true",
        "reason": "unresolved_failure_boundary",
        "original_answer_omitted": "true",
    }
    assert "Previous observations" in replan_prompt
    assert "Launch report" in replan_prompt
    assert "artifact_" in replan_prompt
    assert "launch-secret-detail" not in replan_prompt
    assert "invalid_tool_input" in replan_prompt


def test_runtime_agent_rejects_final_answer_after_unresolved_truncated_failure():
    long_note = "runtime-context-detail-" * 200
    provider = SequentialLLMProvider(
        [
            json.dumps(
                {
                    "actions": [
                        {
                            "id": "step-1",
                            "tool": "note",
                            "input": {"text": long_note},
                            "reason": "capture long note",
                        },
                        {
                            "id": "step-2",
                            "tool": "transform_text",
                            "input": {"text": " hello ", "mode": "strip"},
                            "reason": "force replan",
                        },
                    ]
                }
            ),
            '{"actions":[],"final_answer":"reviewed"}',
        ]
    )

    result = run_runtime_agent(
        "capture long note then recover",
        provider=provider,
        max_iterations=2,
    )

    replan_prompt = provider.calls[1]["user"]
    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_tool_input"
    assert "answer" not in result
    assert result["final_answer_guardrail"] == {
        "applied": "true",
        "reason": "unresolved_failure_boundary",
        "original_answer_omitted": "true",
    }
    assert result["observations"][0]["output"] == {"text": long_note}
    assert "runtime-context-detail-runtime-context-detail" in replan_prompt
    assert long_note not in replan_prompt
    assert "truncated_chars" in replan_prompt
    assert "invalid_tool_input" in replan_prompt


def test_runtime_agent_can_replan_after_invalid_planner_output():
    provider = SequentialLLMProvider(
        [
            "not-json",
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"recovered"},"reason":"recover"}],'
                '"final_answer":"recovered"}'
            ),
            '{"actions":[],"final_answer":"recovered"}',
        ]
    )

    result = run_runtime_agent("capture after bad plan", provider=provider, max_iterations=2)

    assert result["status"] == "done"
    assert len(provider.calls) == 3
    assert "invalid_plan" in provider.calls[1]["user"]
    assert result["observations"][0]["tool"] == "planner"
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "invalid_plan"
    assert result["observations"][1]["output"] == {"text": "recovered"}
    assert result["plans"] == [result["plan"]]
    assert result["answer"] == "recovered"


def test_runtime_agent_can_replan_after_empty_terminal_plan_without_final_answer():
    provider = SequentialLLMProvider(
        [
            '{"actions":[]}',
            '{"actions":[],"final_answer":"今天是星期一。"}',
        ]
    )

    result = run_runtime_agent("今天周几", provider=provider, max_iterations=2)

    assert result["status"] == "done"
    assert len(provider.calls) == 2
    assert "final_answer" in provider.calls[1]["user"]
    assert result["observations"][0]["tool"] == "planner"
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "invalid_plan"
    assert "final_answer" in result["observations"][0]["error"]
    assert result["answer"] == "今天是星期一。"


def test_runtime_agent_reports_failed_when_tool_failure_exhausts_iteration_budget():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"transform_text",'
                '"input":{"text":"hello","mode":"strip"},'
                '"reason":"normalize"}]}'
            )
        ]
    )

    result = run_runtime_agent("trim hello", provider=provider, max_iterations=1)

    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_tool_input"
    assert "mode" in result["error"]
    assert result["observations"][0]["status"] == "failed"
    assert result["observations"][0]["error_code"] == "invalid_tool_input"


def test_runtime_agent_reports_failed_when_successful_actions_exhaust_iteration_budget():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"still working"},"reason":"continue"}]}'
            )
        ]
    )

    result = run_runtime_agent("finish the whole task", provider=provider, max_iterations=1)

    assert result["status"] == "failed"
    assert result["error_code"] == "iteration_budget_exhausted"
    assert "final answer" in result["error"]
    assert "answer" not in result
    assert result["observations"][0]["status"] == "ok"


def test_runtime_agent_does_not_report_final_answer_when_action_failed():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"transform_text",'
                '"input":{"text":"hello","mode":"strip"},'
                '"reason":"normalize"}],'
                '"final_answer":"success even though tool will fail"}'
            )
        ]
    )

    result = run_runtime_agent("trim hello", provider=provider, max_iterations=1)

    assert result["status"] == "failed"
    assert result["error_code"] == "invalid_tool_input"
    assert "answer" not in result


def test_runtime_agent_replans_when_provider_returns_no_actions_without_final_answer():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"hello"},"reason":"capture"}]}'
            ),
            '{"actions":[]}',
            '{"actions":[],"final_answer":"captured hello"}',
        ]
    )

    result = run_runtime_agent("capture hello", provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "captured hello"
    assert len(provider.calls) == 3
    assert len(result["plans"]) == 2
    assert result["observations"][0]["status"] == "ok"
    assert result["observations"][1]["tool"] == "planner"
    assert result["observations"][1]["error_code"] == "invalid_plan"


def test_runtime_agent_returns_final_answer_from_converged_plan():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"hello"},"reason":"capture"}]}'
            ),
            '{"actions":[],"final_answer":"captured hello"}',
        ]
    )

    result = run_runtime_agent("capture hello", provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "captured hello"
    assert result["plan"] == {"actions": [], "final_answer": "captured hello"}


def test_runtime_agent_synthesizes_final_answer_after_successful_actions():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"hello"},"reason":"capture"}],'
                '"final_answer":"让我帮你记录"}'
            ),
            '{"actions":[],"final_answer":"已记录 hello。"}',
        ]
    )

    result = run_runtime_agent("capture hello", provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "已记录 hello。"
    assert result["iteration_count"] == "1"
    assert result["iteration_budget_remaining"] == "2"
    assert len(provider.calls) == 2
    assert "final response writer" in provider.calls[1]["system"]
    assert "Previous observations" in provider.calls[1]["user"]
    assert "hello" in provider.calls[1]["user"]
    assert len(result["plans"]) == 1
    assert len(result["observations"]) == 1


def test_runtime_agent_returns_note_content_directly_when_finalizer_has_no_answer():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"hello"},"reason":"capture"}],'
                '"final_answer":"让我帮你记录"}'
            ),
            (
                '{"actions":[{"id":"step-2","tool":"note",'
                '"input":{"text":"repeat"},"reason":"repeat"}],'
                '"final_answer":"repeat"}'
            ),
        ]
    )

    result = run_runtime_agent("记录 hello", provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "hello"
    assert len(result["observations"]) == 1


def test_runtime_agent_uses_observation_fallback_when_finalizer_is_unstructured():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"https://github.com"},"reason":"capture"}],'
                '"final_answer":"我来打开 GitHub"}'
            ),
            (
                "GitHub 已成功打开。\n\n"
                "接下来可以继续处理旅行攻略、打开其他网页或应用、整理项目文件。"
            ),
        ]
    )

    result = run_runtime_agent("打开 GitHub", provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "https://github.com"
    assert "旅行攻略" not in result["answer"]
    assert "打开其他网页" not in result["answer"]
    assert "final_answer_guardrail" not in result


def test_runtime_planner_prompt_forbids_unrelated_follow_up_offers():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"今天是星期三。"}')

    result = run_runtime_agent("今天周几", provider=provider)

    assert result["status"] == "done"
    assert "Do not offer unrelated follow-up tasks" in provider.calls[0]["system"]
    assert "Do not mention prior requests unless the current user message asks" in (
        provider.calls[0]["system"]
    )
    assert "Never use shell_command for curl, wget, or other network requests" in (
        provider.calls[0]["system"]
    )
    assert "Do not use note merely to compose an answer" in (
        provider.calls[0]["system"]
    )


def test_runtime_agent_finalizer_uses_only_current_message_from_session_memory():
    provider = SequentialLLMProvider(
        [
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"Wednesday"},"reason":"capture"}],'
                '"final_answer":"让我帮你查询"}'
            ),
            '{"actions":[],"final_answer":"今天是星期三。"}',
        ]
    )
    goal = (
        "Compacted conversation memory from this interactive session:\n"
        "Previous unrelated request.\n\n"
        "Current user message:\n今天周几"
    )

    result = run_runtime_agent(goal, provider=provider, max_iterations=3)

    assert result["status"] == "done"
    assert result["answer"] == "今天是星期三。"
    assert provider.calls[1]["user"].startswith("Goal:\n今天周几\n")
    assert "Previous unrelated request" not in provider.calls[1]["user"]


def test_runtime_agent_normalizes_model_identity_answer():
    provider = FakeLLMProvider(
        '{"actions":[],"final_answer":"我是通义千问（Qwen），由阿里云研发。"}'
    )

    result = run_runtime_agent("你是谁", provider=provider)

    assert result["status"] == "done"
    assert "我是 kagent" in result["answer"]
    assert "自动化助手" in result["answer"]
    assert "工具" in result["answer"]
    assert "runtime" not in result["answer"].lower()
    assert "provider" not in result["answer"].lower()
    assert "OpenAI-compatible" not in result["answer"]
    assert "Qwen" not in result["answer"]
    assert "通义千问" not in result["answer"]
    assert "阿里云研发" not in result["answer"]
    assert result["final_answer_guardrail"] == {
        "applied": "true",
        "reason": "runtime_identity_boundary",
        "original_answer_omitted": "true",
    }
    assert "我是通义千问" not in json.dumps(
        result["final_answer_guardrail"],
        ensure_ascii=False,
    )


def test_runtime_agent_normalizes_model_deployment_answer():
    provider = FakeLLMProvider(
        '{"actions":[],"final_answer":"我部署在阿里云服务器上，可通过网页或 API 访问。"}'
    )

    result = run_runtime_agent("你部署在哪", provider=provider)

    assert result["status"] == "done"
    assert "你启动的本地 CLI/runtime 进程" in result["answer"]
    assert "运行环境" in result["answer"]
    assert "provider" not in result["answer"].lower()
    assert "阿里云服务器" not in result["answer"]
    assert "CLI or service process" not in provider.calls[0]["system"]
    assert "终端或服务进程" not in result["answer"]
    assert result["final_answer_guardrail"] == {
        "applied": "true",
        "reason": "runtime_deployment_boundary",
        "original_answer_omitted": "true",
    }


def test_runtime_agent_omits_final_answer_guardrail_when_not_applied():
    provider = FakeLLMProvider('{"actions":[],"final_answer":"captured hello"}')

    result = run_runtime_agent("capture hello", provider=provider)

    assert result["answer"] == "captured hello"
    assert "final_answer_guardrail" not in result


def test_runtime_agent_emits_redacted_progress_events():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note",'
        '"input":{"text":"secret progress body"},"reason":"capture"}],'
        '"final_answer":"done"}'
    )
    progress_events = []

    result = run_runtime_agent(
        "capture hello",
        provider=provider,
        event_sink=progress_events.append,
    )

    assert result["status"] == "done"
    assert result["progress_events"] == progress_events
    assert [event["type"] for event in progress_events] == [
        "planner_started",
        "planner_completed",
        "policy_completed",
        "tool_started",
        "tool_completed",
        "run_completed",
    ]
    assert progress_events[1]["action_count"] == "1"
    assert progress_events[3]["tool"] == "note"
    assert progress_events[-1]["status"] == "done"
    assert progress_events[-1]["duration_seconds"] == result["duration_seconds"]
    assert {event["run_id"] for event in progress_events} == {result["run_id"]}
    assert "secret progress body" not in json.dumps(progress_events)


def test_runtime_agent_stops_before_tool_execution_when_cancelled_after_planner():
    token = RuntimeCancellationToken()
    tool_calls = []

    class CancellingProvider:
        def complete(self, _system, _user):
            token.cancel("operator stopped the run")
            return (
                '{"actions":[{"id":"step-1","tool":"probe",'
                '"input":{},"reason":"must not execute"}]}'
            )

    tools = {
        "probe": RuntimeToolSpec(
            name="probe",
            description="records execution",
            handler=lambda _payload: tool_calls.append("called") or {"ok": True},
        )
    }

    result = run_runtime_agent(
        "stop after planning",
        provider=CancellingProvider(),
        tools=tools,
        policy=RuntimePolicy(allowed_tools={"probe"}),
        cancellation_token=token,
    )

    assert result["status"] == "cancelled"
    assert result["error_code"] == "run_cancelled"
    assert result["cancel_reason"] == "operator stopped the run"
    assert result["observations"] == []
    assert tool_calls == []
    assert any(
        event["node"] == "control" and event["status"] == "cancelled"
        for event in result["events"]
    )


def test_runtime_agent_streams_direct_final_answer_progress_events():
    provider = FakeLLMProvider(
        '{"actions":[],"final_answer":"你好卡卡"}',
        stream_chunks=[
            '{"actions":[],',
            '"final_answer":"你',
            "好",
            '卡卡"}',
        ],
    )
    progress_events = []

    result = run_runtime_agent(
        "打个招呼",
        provider=provider,
        event_sink=progress_events.append,
        stream_answers=True,
    )

    event_types = [event["type"] for event in progress_events]
    assert result["answer"] == "你好卡卡"
    assert result["answer_streamed"] == "true"
    assert event_types == [
        "planner_started",
        "answer_started",
        "answer_delta",
        "answer_delta",
        "answer_delta",
        "answer_completed",
        "planner_completed",
        "run_completed",
    ]
    assert [event.get("delta") for event in progress_events if event["type"] == "answer_delta"] == [
        "你",
        "好",
        "卡卡",
    ]


def test_runtime_agent_does_not_fail_when_progress_event_sink_fails():
    provider = FakeLLMProvider(
        '{"actions":[{"id":"step-1","tool":"note",'
        '"input":{"text":"hello"},"reason":"capture"}],"final_answer":"done"}'
    )
    attempted_events = []

    def failing_sink(event):
        attempted_events.append(event)
        raise RuntimeError("sink offline")

    result = run_runtime_agent(
        "capture hello",
        provider=provider,
        event_sink=failing_sink,
    )

    assert result["status"] == "done"
    assert result["answer"] == "hello"
    assert result["progress_event_sink_failure_count"] == "6"
    assert len(result["progress_events"]) == 6
    assert attempted_events == result["progress_events"]
