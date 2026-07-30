from pathlib import Path

from kagent.cli.runtime_session import StdioRuntimeSession
from kagent.runtime.action_graph import (
    execute_action_graph_node,
    mark_action_graph_node,
    prepare_action_graph_node,
)
from kagent.runtime.checkpoint_state import (
    CheckpointHandoff,
    RuntimeGraphContext,
    RuntimeGraphState,
    checkpoint_plan_projection,
    checkpoint_safe_value,
)
from kagent.runtime.run_coordinator import RunCoordinator


def test_checkpoint_handoff_keeps_original_plan_out_of_projection():
    handoff = CheckpointHandoff()
    sensitive_plan = {
        "actions": [
            {
                "id": "step-1",
                "tool": "note",
                "input": {"api_key": "secret-value"},
            }
        ]
    }

    token, projection = handoff.store_planned(sensitive_plan)

    assert "secret-value" not in str(projection)
    assert handoff.consume_planned(token) == sensitive_plan
    assert handoff.consume_planned(token) is None


def test_checkpoint_handoff_advances_action_once_before_side_effects():
    handoff = CheckpointHandoff()
    plan_token, _projection = handoff.store_planned({"actions": []})
    action = {
        "id": "step-1",
        "tool": "note",
        "input": {"text": "hello"},
    }

    prepared_token = handoff.prepare_action(plan_token, action)
    execution_token = handoff.mark_executing(prepared_token)

    assert handoff.consume_executing(execution_token) == action
    assert handoff.consume_executing(execution_token) is None
    assert handoff.is_empty


def test_stdio_module_is_transport_and_session_has_lifecycle_ownership():
    assert StdioRuntimeSession.__module__ == "kagent.cli.runtime_session"
    source = Path("src/kagent/cli/stdio_runtime.py").read_text(encoding="utf-8")
    assert "threading.Thread" not in source
    assert "class PendingApproval" not in source


def test_agent_module_composes_graph_and_coordinator_owns_run_loop():
    agent_source = Path("src/kagent/runtime/agent.py").read_text(encoding="utf-8")

    assert "def build_runtime_graph(" in agent_source
    assert RunCoordinator.__module__ == "kagent.runtime.run_coordinator"
    assert "def _run_runtime_agent_loop(" not in agent_source


def test_source_ownership_keeps_checkpoint_contract_independent():
    checkpoint_state = Path("src/kagent/runtime/checkpoint_state.py").read_text(
        encoding="utf-8"
    )

    assert "from kagent.runtime.tools import RuntimeToolSpec" not in checkpoint_state


def test_provider_facade_and_patch_store_hide_private_implementation():
    assert not Path("src/kagent/runtime/checkpoint_storage.py").exists()
    violations = []
    for path in Path("src/kagent").rglob("*.py"):
        if path == Path("src/kagent/providers/llm.py"):
            continue
        if Path("src/kagent/providers/_llm") in path.parents:
            continue
        if "kagent.providers._llm" in path.read_text(encoding="utf-8"):
            violations.append(str(path))
    assert violations == []


def test_deleted_runtime_modules_and_fallback_name_do_not_return():
    production = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path("src/kagent").rglob("*.py")
    )
    assert "kagent.runtime.types" not in production
    assert "checkpoint_storage" not in production
    assert '"status": "legacy"' not in production


def test_single_action_graph_nodes_live_outside_runtime_agent_module():
    assert prepare_action_graph_node.__module__ == "kagent.runtime.action_graph"
    assert mark_action_graph_node.__module__ == "kagent.runtime.action_graph"
    assert execute_action_graph_node.__module__ == "kagent.runtime.action_graph"


def test_checkpoint_state_module_owns_durable_graph_contracts():
    assert RuntimeGraphState.__module__ == "kagent.runtime.checkpoint_state"
    assert RuntimeGraphContext.__module__ == "kagent.runtime.checkpoint_state"
    assert checkpoint_safe_value({"value": object()}) == {
        "value": "[unsupported object]"
    }
    projected, changed = checkpoint_plan_projection(
        {"input": {"api_key": "secret-value"}}
    )
    assert projected == {"input": {"api_key": "[REDACTED]"}}
    assert changed is True
