"""Build runtime skill discovery and bounded delegation tools."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Dict

from kagent.runtime._tools.contract import RuntimeToolSpec
from kagent.runtime.skills import RuntimeSkillRegistry

_DELEGATE_GOAL_MAX_LENGTH = 4000

_DELEGATE_MAX_ITERATIONS = 3

_RUNTIME_SKILLS_DIR_ENV_VARS = (
    "KAGENT_RUNTIME_SKILLS_DIR",
    "KAGENT_SKILLS_DIR",
)

_DELEGATE_TASK_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "child_run_id",
        "status",
        "answer",
        "error_code",
        "child_iteration_count",
        "child_observation_count",
    ],
    "properties": {
        "child_run_id": {"type": "string"},
        "status": {
            "type": "string",
            "enum": ["done", "failed", "requires_approval", "cancelled"],
        },
        "answer": {"type": "string"},
        "error_code": {"type": "string"},
        "child_iteration_count": {"type": "string"},
        "child_observation_count": {"type": "string"},
    },
    "additionalProperties": False,
}

_SKILL_LIST_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["skills", "skill_count"],
    "properties": {
        "skills": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "description", "tags"],
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
        },
        "skill_count": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_SKILL_GET_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["name", "description", "instructions", "tags"],
    "properties": {
        "name": {"type": "string"},
        "description": {"type": "string"},
        "instructions": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "additionalProperties": False,
}


def _skill_list(
    _input_payload: Dict[str, Any],
    *,
    runtime_skills_dir: str = "",
) -> Dict[str, Any]:
    skills = _runtime_skill_registry(runtime_skills_dir).list_skills()
    return {"skills": skills, "skill_count": len(skills)}


def _skill_get(
    input_payload: Dict[str, Any],
    *,
    runtime_skills_dir: str = "",
) -> Dict[str, Any]:
    name = input_payload.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    return _runtime_skill_registry(runtime_skills_dir).get_skill(name.strip())


def _runtime_skill_registry(runtime_skills_dir: str = "") -> RuntimeSkillRegistry:
    if runtime_skills_dir.strip():
        return RuntimeSkillRegistry(runtime_skills_dir.strip())
    for env_var in _RUNTIME_SKILLS_DIR_ENV_VARS:
        configured = os.environ.get(env_var, "").strip()
        if configured:
            return RuntimeSkillRegistry(configured)
    return RuntimeSkillRegistry(Path.cwd() / ".kagent" / "skills")


def _delegate_task(
    input_payload: Dict[str, Any],
    *,
    delegate_runner: Callable[[str, int], Dict[str, Any]] | None,
) -> Dict[str, Any]:
    if delegate_runner is None:
        raise ValueError("delegate runner is not configured")
    goal = input_payload.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal must be a non-empty string")
    max_iterations = int(input_payload.get("max_iterations", 1))
    if max_iterations < 1 or max_iterations > _DELEGATE_MAX_ITERATIONS:
        raise ValueError(f"max_iterations must be between 1 and {_DELEGATE_MAX_ITERATIONS}")
    child = delegate_runner(goal.strip(), max_iterations)
    observations = child.get("observations", [])
    if not isinstance(observations, list):
        observations = []
    return {
        "child_run_id": str(child.get("run_id", "")),
        "status": str(child.get("status", "")),
        "answer": str(child.get("answer", "")),
        "error_code": str(child.get("error_code", "")),
        "child_iteration_count": str(child.get("iteration_count", "")),
        "child_observation_count": str(len(observations)),
    }


def build_skills_tools(
    runtime_skills_dir: str = "",
    *,
    delegate_runner: Callable[[str, int], Dict[str, Any]] | None = None,
    include_delegate_tool: bool = True,
) -> Dict[str, RuntimeToolSpec]:
    tools = {
        "skill_get": RuntimeToolSpec(
            name="skill_get",
            description="Read one installed runtime skill's instructions by name.",
            handler=lambda payload: _skill_get(
                payload,
                runtime_skills_dir=runtime_skills_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string", "minLength": 1, "maxLength": 80},
                },
                "additionalProperties": False,
            },
            output_schema=_SKILL_GET_OUTPUT_SCHEMA,
        ),
        "skill_list": RuntimeToolSpec(
            name="skill_list",
            description="List installed runtime skills available to the agent.",
            handler=lambda payload: _skill_list(
                payload,
                runtime_skills_dir=runtime_skills_dir,
            ),
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            output_schema=_SKILL_LIST_OUTPUT_SCHEMA,
        ),
    }
    if include_delegate_tool:
        tools["delegate_task"] = RuntimeToolSpec(
            name="delegate_task",
            description=(
                "Delegate a bounded subtask to a child kagent runtime. Child "
                "runs return a compact summary and cannot delegate again by default."
            ),
            handler=lambda payload: _delegate_task(
                payload,
                delegate_runner=delegate_runner,
            ),
            input_schema={
                "type": "object",
                "required": ["goal"],
                "properties": {
                    "goal": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _DELEGATE_GOAL_MAX_LENGTH,
                    },
                    "max_iterations": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _DELEGATE_MAX_ITERATIONS,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_DELEGATE_TASK_OUTPUT_SCHEMA,
            timeout_seconds=30.0,
        )
    return tools
