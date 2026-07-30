from __future__ import annotations

import copy
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Protocol, TypedDict
from uuid import uuid4

from kagent.runtime.cancellation import RuntimeCancellationToken
from kagent.runtime.policy import RuntimePolicy
from kagent.runtime.redaction import redact_runtime_text
from kagent.runtime.steering import RuntimeSteeringBuffer

_CHECKPOINT_SECRET_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "bearer",
    "password",
    "secret",
    "token",
)

RuntimeEventSink = Callable[[Dict[str, Any]], None]


class RuntimeToolSpecProtocol(Protocol):
    """The graph context needs only the tool identity, not the registry Module."""

    name: str


class CheckpointHandoff:
    """Keep original action data in-process while checkpoints see projections.

    A handoff advances one plan through planned, prepared, and executing phases.
    Tokens bind checkpoint state to the matching in-memory value; consuming an
    executing value before a side effect prevents uncertain work from replaying.
    """

    def __init__(self) -> None:
        self._planned: tuple[str, Dict[str, Any]] | None = None
        self._prepared: tuple[str, Dict[str, Any]] | None = None
        self._executing: tuple[str, Dict[str, Any]] | None = None

    @property
    def is_empty(self) -> bool:
        return not any((self._planned, self._prepared, self._executing))

    def store_planned(
        self,
        plan: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any]]:
        token = str(uuid4())
        projection, _changed = checkpoint_plan_projection(plan)
        self.clear()
        self._planned = (token, copy.deepcopy(plan))
        return token, projection

    def read_planned(self, token: str) -> Dict[str, Any] | None:
        if self._planned is None or self._planned[0] != token:
            return None
        return copy.deepcopy(self._planned[1])

    def consume_planned(self, token: str) -> Dict[str, Any] | None:
        plan = self.read_planned(token)
        if plan is not None:
            self._planned = None
        return plan

    def discard_planned(self, token: str = "") -> None:
        if self._planned is not None and (not token or self._planned[0] == token):
            self._planned = None

    def prepare_action(self, plan_token: str, action: Dict[str, Any]) -> str:
        if self._planned is not None and self._planned[0] != plan_token:
            return ""
        self._planned = None
        token = str(uuid4())
        self._prepared = (token, copy.deepcopy(action))
        return token

    def discard_prepared(self, token: str = "") -> None:
        if self._prepared is not None and (
            not token or self._prepared[0] == token
        ):
            self._prepared = None

    def mark_executing(self, prepared_token: str) -> str:
        if self._prepared is None or self._prepared[0] != prepared_token:
            return ""
        action = self._prepared[1]
        self._prepared = None
        token = str(uuid4())
        self._executing = (token, action)
        return token

    def consume_executing(self, token: str) -> Dict[str, Any] | None:
        if self._executing is None or self._executing[0] != token:
            return None
        action = copy.deepcopy(self._executing[1])
        self._executing = None
        return action

    def discard_executing(self, token: str = "") -> None:
        if self._executing is not None and (
            not token or self._executing[0] == token
        ):
            self._executing = None

    def clear(self) -> None:
        self._planned = None
        self._prepared = None
        self._executing = None


class RuntimeGraphState(TypedDict, total=False):
    goal: str
    run_id: str
    max_iterations: int
    approved_action_ids: List[str]
    metadata: Dict[str, str]
    tags: List[str]
    started_at: str
    initial_events: List[Dict[str, Any]]
    initial_hook_failure_count: int
    initial_planner: Dict[str, Any]
    initial_progress_events: List[Dict[str, Any]]
    initial_progress_event_sink_failure_count: int
    initial_action_prepared: Dict[str, Any]
    initial_action_phase: Dict[str, Any]
    initial_action_outcome: Dict[str, Any]
    result: Dict[str, Any]
    graph_phases: List[Dict[str, str]]


class RuntimeGraphContext(TypedDict, total=False):
    goal: str
    provider: Any
    policy: RuntimePolicy
    tools: Dict[str, RuntimeToolSpecProtocol]
    cancellation_token: RuntimeCancellationToken
    steering_buffer: RuntimeSteeringBuffer
    event_sink: RuntimeEventSink
    hooks: List[Any]
    runtime_workspace_dir: str
    runtime_skills_dir: str
    stream_answers: bool
    checkpoint_handoff: CheckpointHandoff


def ensure_checkpoint_handoff(context: RuntimeGraphContext) -> CheckpointHandoff:
    handoff = context.get("checkpoint_handoff")
    if handoff is None:
        handoff = CheckpointHandoff()
        context["checkpoint_handoff"] = handoff
    return handoff


def checkpoint_safe_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_runtime_text(value)
    if isinstance(value, dict):
        return {
            redact_runtime_text(str(key)): checkpoint_safe_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [checkpoint_safe_value(item) for item in value]
    return f"[unsupported {type(value).__name__}]"


def checkpoint_plan_projection(value: Any, *, key: str = "") -> tuple[Any, bool]:
    if key and any(part in key.lower() for part in _CHECKPOINT_SECRET_KEY_PARTS):
        return "[REDACTED]", True
    if value is None or isinstance(value, (bool, int, float)):
        return value, False
    if isinstance(value, str):
        redacted = redact_runtime_text(value)
        return redacted, redacted != value
    if isinstance(value, dict):
        projection: Dict[str, Any] = {}
        changed = False
        for raw_key, item in value.items():
            projected_key = str(raw_key)
            projected_item, item_changed = checkpoint_plan_projection(
                item,
                key=projected_key,
            )
            projection[projected_key] = projected_item
            changed = changed or item_changed
        return projection, changed
    if isinstance(value, (list, tuple)):
        projection = []
        changed = False
        for item in value:
            projected_item, item_changed = checkpoint_plan_projection(item)
            projection.append(projected_item)
            changed = changed or item_changed
        return projection, changed
    return f"[unsupported {type(value).__name__}]", True


def append_graph_phase(
    phases: List[Dict[str, str]] | None,
    node: str,
    started_at: str,
    started_timer: float,
) -> List[Dict[str, str]]:
    return [
        *(phases or []),
        {
            "node": node,
            "status": "ok",
            **timing_fields(started_at, started_timer),
        },
    ]


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def timing_fields(started_at: str, started_timer: float) -> Dict[str, str]:
    return {
        "started_at": started_at,
        "completed_at": utc_timestamp(),
        "duration_seconds": duration_since(started_timer),
    }


def duration_since(started_at: float) -> str:
    return f"{time.perf_counter() - started_at:.4f}"
