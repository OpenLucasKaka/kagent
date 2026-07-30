"""Own plan parsing and every dependency-input rule used by the runtime.

Planner output enters through :func:`parse_agent_plan`; execution resolves an
``AgentAction`` through :func:`resolve_action_input`. Keeping JSON Pointer and
dependency validation here prevents the run loop from carrying plan internals.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping

MAX_PLAN_ACTIONS = 50
MAX_ACTION_REASON_CHARS = 2000
MAX_PLAN_FINAL_ANSWER_CHARS = 20000
_PLAN_FIELDS = {"actions", "final_answer"}
_ACTION_FIELDS = {"id", "tool", "input", "reason", "depends_on"}


@dataclass(frozen=True)
class AgentAction:
    id: str
    tool: str
    input: Dict[str, Any]
    reason: str = ""
    depends_on: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "id": self.id,
            "tool": self.tool,
            "input": self.input,
            "reason": self.reason,
        }
        if self.depends_on:
            payload["depends_on"] = self.depends_on
        return payload


@dataclass(frozen=True)
class AgentPlan:
    actions: List[AgentAction]
    final_answer: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "actions": [action.to_dict() for action in self.actions]
        }
        if self.final_answer:
            payload["final_answer"] = self.final_answer
        return payload


@dataclass(frozen=True)
class AgentObservation:
    action_id: str
    tool: str
    status: str
    output: Dict[str, Any]
    error_code: str = ""
    error: str = ""
    started_at: str = ""
    completed_at: str = ""
    duration_seconds: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "action_id": self.action_id,
            "tool": self.tool,
            "status": self.status,
            "output": self.output,
        }
        if self.error_code:
            payload["error_code"] = self.error_code
        if self.error:
            payload["error"] = self.error
        if self.started_at:
            payload["started_at"] = self.started_at
        if self.completed_at:
            payload["completed_at"] = self.completed_at
        if self.duration_seconds:
            payload["duration_seconds"] = self.duration_seconds
        return payload


@dataclass(frozen=True)
class ResolvedActionInput:
    value: Dict[str, Any]
    dependency_ids: List[str]


def resolve_action_input(
    action: AgentAction,
    observations: Mapping[str, AgentObservation],
) -> ResolvedActionInput:
    reference_count = [0]
    resolved = _resolve_dependency_value(
        action.input,
        set(action.depends_on),
        observations,
        reference_count=reference_count,
        depth=0,
    )
    if not isinstance(resolved, dict):
        raise ValueError("action input must resolve to an object")
    return ResolvedActionInput(value=resolved, dependency_ids=list(action.depends_on))


def materialize_available_dependency_input(
    value: Any,
    observations: Mapping[str, AgentObservation],
) -> Any:
    """Replace references whose observations exist, preserving future ones."""
    if isinstance(value, list):
        return [
            materialize_available_dependency_input(item, observations)
            for item in value
        ]
    if not isinstance(value, dict):
        return copy.deepcopy(value)
    if "$from_action" in value:
        action_id = value["$from_action"]
        observation = observations.get(action_id)
        if observation is None:
            return copy.deepcopy(value)
        if observation.status != "ok":
            raise ValueError(f"dependency did not complete successfully: {action_id}")
        return copy.deepcopy(
            _resolve_json_pointer(
                observation.output,
                value["pointer"],
                action_id=action_id,
            )
        )
    return {
        key: materialize_available_dependency_input(item, observations)
        for key, item in value.items()
    }


def parse_agent_plan(text: str) -> AgentPlan:
    payload = _parse_plan_json_object(text)
    if not isinstance(payload, dict):
        raise ValueError("plan must be a JSON object")
    _reject_unknown_fields(payload, _PLAN_FIELDS, "plan")
    actions_payload = payload.get("actions")
    if not isinstance(actions_payload, list):
        raise ValueError("plan actions must be a list")
    if len(actions_payload) > MAX_PLAN_ACTIONS:
        raise ValueError(f"plan actions must contain at most {MAX_PLAN_ACTIONS} item(s)")
    final_answer = payload.get("final_answer", "")
    if not isinstance(final_answer, str):
        raise ValueError("final_answer must be a string")
    if len(final_answer) > MAX_PLAN_FINAL_ANSWER_CHARS:
        raise ValueError(
            f"final_answer must contain at most {MAX_PLAN_FINAL_ANSWER_CHARS} character(s)"
        )

    actions = []
    seen_action_ids = set()
    for index, action_payload in enumerate(actions_payload):
        if not isinstance(action_payload, dict):
            raise ValueError(f"action {index} must be an object")
        _reject_unknown_fields(action_payload, _ACTION_FIELDS, "action")
        action_id = action_payload.get("id")
        if not isinstance(action_id, str) or not action_id.strip():
            raise ValueError("action id is required")
        if action_id != action_id.strip():
            raise ValueError("action id must not contain surrounding whitespace")
        if action_id in seen_action_ids:
            raise ValueError(f"duplicate action id: {action_id}")
        tool = action_payload.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            raise ValueError("action tool is required")
        if tool != tool.strip():
            raise ValueError("action tool must not contain surrounding whitespace")
        action_input = action_payload.get("input", {})
        if not isinstance(action_input, dict):
            raise ValueError("action input must be an object")
        reason = action_payload.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError("action reason must be a string")
        if len(reason) > MAX_ACTION_REASON_CHARS:
            raise ValueError(
                f"action reason must contain at most {MAX_ACTION_REASON_CHARS} character(s)"
            )
        depends_on = _parse_action_dependencies(
            action_payload.get("depends_on", []),
            seen_action_ids,
        )
        _validate_dependency_references(action_input, set(depends_on))
        seen_action_ids.add(action_id)
        actions.append(
            AgentAction(
                id=action_id,
                tool=tool,
                input=action_input,
                reason=reason,
                depends_on=depends_on,
            )
        )
    return AgentPlan(actions=actions, final_answer=final_answer)


def _parse_plan_json_object(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        strict_error = exc
    decoder = json.JSONDecoder()
    candidates = []
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            payload, _end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "actions" in payload:
            candidates.append(payload)
    if candidates:
        return candidates[-1]
    raise ValueError(f"plan JSON is invalid: {strict_error}") from strict_error


def _reject_unknown_fields(
    payload: Dict[str, Any],
    allowed_fields: set,
    label: str,
) -> None:
    for field_name in payload:
        if field_name not in allowed_fields:
            raise ValueError(f"{label} field is not allowed: {field_name}")


def _parse_action_dependencies(value: Any, seen_action_ids: set) -> List[str]:
    if not isinstance(value, list):
        raise ValueError("action depends_on must be a list")
    dependencies = []
    seen_dependencies = set()
    for dependency in value:
        if not isinstance(dependency, str):
            raise ValueError("action dependency must be a string")
        if not dependency.strip():
            raise ValueError("action dependency is required")
        if dependency != dependency.strip():
            raise ValueError("action dependency must not contain surrounding whitespace")
        if dependency not in seen_action_ids:
            raise ValueError(f"unknown or later action dependency: {dependency}")
        if dependency in seen_dependencies:
            raise ValueError(f"duplicate action dependency: {dependency}")
        seen_dependencies.add(dependency)
        dependencies.append(dependency)
    return dependencies


def _validate_dependency_references(
    value: Any,
    declared_dependencies: set[str],
    *,
    depth: int = 0,
    reference_count: List[int] | None = None,
) -> None:
    if depth > 20:
        raise ValueError("dependency input nesting exceeds 20 levels")
    active_reference_count = reference_count or [0]
    if isinstance(value, list):
        for item in value:
            _validate_dependency_references(
                item,
                declared_dependencies,
                depth=depth + 1,
                reference_count=active_reference_count,
            )
        return
    if not isinstance(value, dict):
        return
    if "$from_action" in value:
        if set(value) != {"$from_action", "pointer"}:
            raise ValueError(
                "dependency reference must contain only $from_action and pointer"
            )
        active_reference_count[0] += 1
        if active_reference_count[0] > 50:
            raise ValueError("action input contains more than 50 dependency references")
        action_id = value.get("$from_action")
        pointer = value.get("pointer")
        if not isinstance(action_id, str) or action_id not in declared_dependencies:
            raise ValueError("dependency reference must name a declared dependency")
        if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
            raise ValueError(
                "dependency reference pointer must be empty or start with /"
            )
        return
    for item in value.values():
        _validate_dependency_references(
            item,
            declared_dependencies,
            depth=depth + 1,
            reference_count=active_reference_count,
        )


def _resolve_dependency_value(
    value: Any,
    declared_dependencies: set[str],
    observations: Mapping[str, AgentObservation],
    *,
    reference_count: List[int],
    depth: int,
) -> Any:
    if depth > 20:
        raise ValueError("dependency input nesting exceeds 20 levels")
    if isinstance(value, list):
        return [
            _resolve_dependency_value(
                item,
                declared_dependencies,
                observations,
                reference_count=reference_count,
                depth=depth + 1,
            )
            for item in value
        ]
    if not isinstance(value, dict):
        return copy.deepcopy(value)
    if "$from_action" in value:
        if set(value) != {"$from_action", "pointer"}:
            raise ValueError(
                "dependency reference must contain only $from_action and pointer"
            )
        reference_count[0] += 1
        if reference_count[0] > 50:
            raise ValueError("action input contains more than 50 dependency references")
        action_id = value.get("$from_action")
        pointer = value.get("pointer")
        if not isinstance(action_id, str) or action_id not in declared_dependencies:
            raise ValueError("dependency reference must name a declared dependency")
        if not isinstance(pointer, str):
            raise ValueError("dependency reference pointer must be a string")
        observation = observations.get(action_id)
        if observation is None or observation.status != "ok":
            raise ValueError(f"dependency did not complete successfully: {action_id}")
        return copy.deepcopy(
            _resolve_json_pointer(observation.output, pointer, action_id=action_id)
        )
    return {
        key: _resolve_dependency_value(
            item,
            declared_dependencies,
            observations,
            reference_count=reference_count,
            depth=depth + 1,
        )
        for key, item in value.items()
    }


def _resolve_json_pointer(value: Any, pointer: str, *, action_id: str) -> Any:
    if pointer == "":
        return value
    if not pointer.startswith("/"):
        raise ValueError("dependency reference pointer must be empty or start with /")
    current = value
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        if isinstance(current, list) and part.isdigit():
            index = int(part)
            if index < len(current):
                current = current[index]
                continue
        raise ValueError(f"dependency pointer does not exist: {action_id}{pointer}")
    return current
