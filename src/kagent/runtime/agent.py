"""Define the LangGraph runtime and expose the stable run entrypoint.

The graph topology is defined here; action checkpoint nodes live in action_graph,
while RunCoordinator owns the mutable plan-act-observe-replan lifecycle.
"""

from __future__ import annotations

import warnings
from contextlib import nullcontext
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from kagent.runtime.action_graph import (
    execute_action_graph_node,
    mark_action_graph_node,
    prepare_action_graph_node,
    route_after_mark_action,
    route_after_planner,
    route_after_prepare_action,
)
from kagent.runtime.cancellation import RuntimeCancellationToken
from kagent.runtime.checkpoint_state import (
    RuntimeEventSink,
    RuntimeGraphContext,
    RuntimeGraphState,
)
from kagent.runtime.metadata import validate_runtime_metadata, validate_runtime_tags
from kagent.runtime.policy import RuntimePolicy
from kagent.runtime.redaction import redact_runtime_text
from kagent.runtime.run_coordinator import (
    MAX_PLANNER_OBSERVATION_STRING_CHARS as MAX_PLANNER_OBSERVATION_STRING_CHARS,
)
from kagent.runtime.run_coordinator import (
    RUNTIME_TRACE_TYPE as RUNTIME_TRACE_TYPE,
)
from kagent.runtime.run_coordinator import (
    _runtime_finalize_graph_node,
    _runtime_loop_graph_node,
    _runtime_planner_graph_node,
    _runtime_prepare_graph_node,
)
from kagent.runtime.steering import RuntimeSteeringBuffer
from kagent.runtime.tools import RuntimeToolSpec, default_runtime_tools


def build_runtime_graph(
    *,
    checkpointer: Any = None,
    interrupt_after: List[str] | None = None,
):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            from langchain_core._api.deprecation import (
                suppress_langchain_deprecation_warning,
            )
        except ImportError:
            suppress_langchain_deprecation_warning = nullcontext
        with suppress_langchain_deprecation_warning():
            from langgraph.graph import END, StateGraph

    graph = StateGraph(RuntimeGraphState, context_schema=RuntimeGraphContext)
    graph.add_node("prepare", _runtime_prepare_graph_node)
    graph.add_node("planner", _runtime_planner_graph_node)
    graph.add_node("prepare_action", prepare_action_graph_node)
    graph.add_node("mark_action_executing", mark_action_graph_node)
    graph.add_node("execute_action", execute_action_graph_node)
    graph.add_node("runtime_loop", _runtime_loop_graph_node)
    graph.add_node("finalize", _runtime_finalize_graph_node)
    graph.set_entry_point("prepare")
    graph.add_edge("prepare", "planner")
    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "prepare_action": "prepare_action",
            "runtime_loop": "runtime_loop",
        },
    )
    graph.add_conditional_edges(
        "prepare_action",
        route_after_prepare_action,
        {
            "mark_action_executing": "mark_action_executing",
            "runtime_loop": "runtime_loop",
        },
    )
    graph.add_conditional_edges(
        "mark_action_executing",
        route_after_mark_action,
        {
            "execute_action": "execute_action",
            "runtime_loop": "runtime_loop",
        },
    )
    graph.add_edge("execute_action", "runtime_loop")
    graph.add_edge("runtime_loop", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(
        checkpointer=checkpointer,
        interrupt_after=interrupt_after,
        name="kagent-runtime",
    )


def runtime_topology() -> Dict[str, List[str] | str]:
    return {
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


def run_runtime_agent(
    goal: str,
    *,
    provider: Any,
    run_id: str = "",
    cancellation_token: Optional[RuntimeCancellationToken] = None,
    steering_buffer: Optional[RuntimeSteeringBuffer] = None,
    policy: Optional[RuntimePolicy] = None,
    tools: Optional[Dict[str, RuntimeToolSpec]] = None,
    max_iterations: int = 1,
    approved_action_ids: Optional[Set[str]] = None,
    metadata: Optional[Dict[str, str]] = None,
    tags: Optional[List[str]] = None,
    event_sink: Optional[RuntimeEventSink] = None,
    hooks: Optional[List[Any]] = None,
    runtime_workspace_dir: str = "",
    runtime_skills_dir: str = "",
    stream_answers: bool = False,
    checkpointer: Any = None,
) -> Dict[str, Any]:
    if max_iterations < 1:
        raise ValueError("max_iterations must be at least 1")
    resolved_run_id = run_id.strip() or str(uuid4())
    normalized_metadata, metadata_error = validate_runtime_metadata(metadata)
    if metadata_error:
        raise ValueError(metadata_error)
    normalized_tags, tags_error = validate_runtime_tags(tags)
    if tags_error:
        raise ValueError(tags_error)
    graph = build_runtime_graph(checkpointer=checkpointer)
    state: RuntimeGraphState = {
        "goal": redact_runtime_text(goal),
        "run_id": resolved_run_id,
        "max_iterations": max_iterations,
        "approved_action_ids": sorted(approved_action_ids or set()),
        "metadata": normalized_metadata,
        "tags": [redact_runtime_text(tag) for tag in normalized_tags],
    }
    context: RuntimeGraphContext = {
        "goal": goal,
        "provider": provider,
        "runtime_workspace_dir": runtime_workspace_dir,
        "runtime_skills_dir": runtime_skills_dir,
        "stream_answers": stream_answers,
    }
    active_policy = policy or RuntimePolicy()

    def delegate_child(child_goal: str, child_max_iterations: int) -> Dict[str, Any]:
        return run_runtime_agent(
            child_goal,
            provider=provider,
            cancellation_token=cancellation_token,
            policy=active_policy,
            tools=default_runtime_tools(
                runtime_workspace_dir=runtime_workspace_dir,
                runtime_skills_dir=runtime_skills_dir,
                include_delegate_tool=False,
            ),
            max_iterations=child_max_iterations,
            metadata=normalized_metadata,
            tags=normalized_tags,
            runtime_workspace_dir=runtime_workspace_dir,
            runtime_skills_dir=runtime_skills_dir,
        )

    context["policy"] = active_policy
    context["tools"] = tools or default_runtime_tools(
        runtime_workspace_dir=runtime_workspace_dir,
        runtime_skills_dir=runtime_skills_dir,
        delegate_runner=delegate_child,
    )
    if cancellation_token is not None:
        context["cancellation_token"] = cancellation_token
    if steering_buffer is not None:
        context["steering_buffer"] = steering_buffer
    if event_sink is not None:
        context["event_sink"] = event_sink
    if hooks is not None:
        context["hooks"] = hooks
    config = {"configurable": {"thread_id": resolved_run_id}}
    if checkpointer is not None and checkpointer.get_tuple(config) is not None:
        raise ValueError("checkpoint thread already exists for run_id")
    final_state = graph.invoke(
        state,
        config=config,
        context=context,
    )
    result = final_state.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("runtime graph did not return a result")
    return result
