"""Define the runtime tool contract, validation, and observation shaping."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict

from kagent.runtime.plan import AgentObservation

RuntimeToolHandler = Callable[[Dict[str, Any]], Dict[str, Any]]


@dataclass(frozen=True)
class RuntimeToolSpec:
    name: str
    description: str
    handler: RuntimeToolHandler
    input_schema: Dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    output_schema: Dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


def execute_runtime_tool(
    registry: Dict[str, RuntimeToolSpec],
    tool_name: str,
    input_payload: Dict[str, Any],
    *,
    action_id: str = "",
) -> AgentObservation:
    started_at = _utc_timestamp()
    started_timer = time.perf_counter()
    tool = registry.get(tool_name)
    if tool is None:
        return AgentObservation(
            action_id=action_id,
            tool=tool_name,
            status="failed",
            output={},
            error_code="tool_not_found",
            error="tool is not registered",
            started_at=started_at,
            completed_at=_utc_timestamp(),
            duration_seconds=_duration_since(started_timer),
        )
    try:
        _validate_tool_input(input_payload, tool.input_schema)
        output = _run_tool_handler(tool, input_payload)
    except TimeoutError as exc:
        return AgentObservation(
            action_id=action_id,
            tool=tool_name,
            status="failed",
            output={},
            error_code="tool_execution_timeout",
            error=str(exc) or "tool execution exceeded timeout",
            started_at=started_at,
            completed_at=_utc_timestamp(),
            duration_seconds=_duration_since(started_timer),
        )
    except ValueError as exc:
        return AgentObservation(
            action_id=action_id,
            tool=tool_name,
            status="failed",
            output={},
            error_code="invalid_tool_input",
            error=str(exc),
            started_at=started_at,
            completed_at=_utc_timestamp(),
            duration_seconds=_duration_since(started_timer),
        )
    except Exception as exc:
        return AgentObservation(
            action_id=action_id,
            tool=tool_name,
            status="failed",
            output={},
            error_code="tool_execution_failed",
            error=str(exc) or type(exc).__name__,
            started_at=started_at,
            completed_at=_utc_timestamp(),
            duration_seconds=_duration_since(started_timer),
        )
    try:
        _validate_tool_input(output, tool.output_schema, "output")
    except ValueError as exc:
        return AgentObservation(
            action_id=action_id,
            tool=tool_name,
            status="failed",
            output={},
            error_code="invalid_tool_output",
            error=str(exc),
            started_at=started_at,
            completed_at=_utc_timestamp(),
            duration_seconds=_duration_since(started_timer),
        )
    return AgentObservation(
        action_id=action_id,
        tool=tool_name,
        status="ok",
        output=output,
        started_at=started_at,
        completed_at=_utc_timestamp(),
        duration_seconds=_duration_since(started_timer),
    )


def _run_tool_handler(
    tool: RuntimeToolSpec,
    input_payload: Dict[str, Any],
) -> Dict[str, Any]:
    output = tool.handler(input_payload)
    if not isinstance(output, dict):
        raise ValueError("output must be an object")
    return output


def _validate_tool_input(value: Any, schema: Dict[str, Any], path: str = "input") -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        _validate_object(value, schema, path)
    elif expected_type == "array":
        _validate_array(value, schema, path)
    elif expected_type == "string":
        if not isinstance(value, str):
            raise ValueError(f"{path} must be a string")
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(value.strip()) < min_length:
            raise ValueError(f"{path} must contain at least {min_length} character(s)")
        max_length = schema.get("maxLength")
        if isinstance(max_length, int) and len(value) > max_length:
            raise ValueError(f"{path} must contain at most {max_length} character(s)")
    elif expected_type == "number":
        if not _is_number(value):
            raise ValueError(f"{path} must be a number")
        minimum = schema.get("minimum")
        if _is_number(minimum) and value < minimum:
            raise ValueError(f"{path} must be at least {minimum:g}")
        maximum = schema.get("maximum")
        if _is_number(maximum) and value > maximum:
            raise ValueError(f"{path} must be at most {maximum:g}")
    elif expected_type == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{path} must be a boolean")

    enum_values = schema.get("enum")
    if isinstance(enum_values, list) and value not in enum_values:
        allowed = ", ".join(str(item) for item in enum_values)
        raise ValueError(f"{path} must be one of: {allowed}")


def _validate_object(value: Any, schema: Dict[str, Any], path: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        properties = {}
    required = schema.get("required", [])
    if not isinstance(required, list):
        required = []
    for key in required:
        if key not in value:
            raise ValueError(f"{path}.{key} is required")
    if schema.get("additionalProperties") is False:
        for key in value:
            if key not in properties:
                raise ValueError(f"{path}.{key} is not allowed")
    for key, property_schema in properties.items():
        if key in value and isinstance(property_schema, dict):
            _validate_tool_input(value[key], property_schema, f"{path}.{key}")


def _validate_array(value: Any, schema: Dict[str, Any], path: str) -> None:
    if not isinstance(value, list):
        raise ValueError(f"{path} must be an array")
    min_items = schema.get("minItems")
    if isinstance(min_items, int) and len(value) < min_items:
        raise ValueError(f"{path} must contain at least {min_items} item(s)")
    max_items = schema.get("maxItems")
    if isinstance(max_items, int) and len(value) > max_items:
        raise ValueError(f"{path} must contain at most {max_items} item(s)")
    item_schema = schema.get("items")
    if isinstance(item_schema, dict):
        for index, item in enumerate(value):
            _validate_tool_input(item, item_schema, f"{path}[{index}]")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _duration_since(started_at: float) -> str:
    return f"{time.perf_counter() - started_at:.4f}"
