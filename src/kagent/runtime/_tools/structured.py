"""Build pure structured-data and task-state tools behind the public tools facade."""

from __future__ import annotations

import hashlib
from typing import Any, Dict

from kagent.runtime._tools.contract import RuntimeToolSpec, _is_number
from kagent.runtime.task_state import TASK_EVENTS, TASK_STATES, TaskStateMachine

_ARTIFACT_KINDS = ("report", "plan", "decision", "data", "message")

_ARTIFACT_FORMATS = ("markdown", "plain_text", "json")

_TASK_STATUSES = ("pending", "in_progress", "blocked", "done", "failed")

_TASK_PRIORITIES = ("low", "normal", "high")

_SHORT_TEXT_MAX_LENGTH = 200

_TASK_TITLE_MAX_LENGTH = 500

_LONG_TEXT_MAX_LENGTH = 20000

_TAGS_MAX_ITEMS = 20

_DECISION_CRITERIA_MAX_ITEMS = 20

_DECISION_OPTIONS_MAX_ITEMS = 50

_RUBRIC_CRITERIA_MAX_ITEMS = 100

_TASK_ITEMS_MAX_ITEMS = 200

_RUBRIC_SEVERITIES = ("low", "normal", "blocking")

_TEXT_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["text"],
    "properties": {"text": {"type": "string"}},
    "additionalProperties": False,
}

_ARTIFACT_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "artifact_id",
        "title",
        "kind",
        "format",
        "content",
        "tags",
        "bytes",
    ],
    "properties": {
        "artifact_id": {"type": "string"},
        "title": {"type": "string"},
        "kind": {"type": "string", "enum": list(_ARTIFACT_KINDS)},
        "format": {"type": "string", "enum": list(_ARTIFACT_FORMATS)},
        "content": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "bytes": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_DECISION_CRITERION_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["name", "weight"],
    "properties": {
        "name": {"type": "string"},
        "weight": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_DECISION_RANKING_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["rank", "name", "score", "scores", "rationale"],
    "properties": {
        "rank": {"type": "number", "minimum": 1},
        "name": {"type": "string"},
        "score": {"type": "number"},
        "scores": {"type": "array", "items": {"type": "number"}},
        "rationale": {"type": "string"},
    },
    "additionalProperties": False,
}

_DECISION_MATRIX_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["question", "criteria", "rankings", "winner"],
    "properties": {
        "question": {"type": "string"},
        "criteria": {
            "type": "array",
            "items": _DECISION_CRITERION_OUTPUT_SCHEMA,
        },
        "rankings": {
            "type": "array",
            "items": _DECISION_RANKING_OUTPUT_SCHEMA,
        },
        "winner": {"type": "string"},
    },
    "additionalProperties": False,
}

_RUBRIC_CRITERION_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["name", "passed", "severity", "evidence"],
    "properties": {
        "name": {"type": "string"},
        "passed": {"type": "boolean"},
        "severity": {"type": "string", "enum": list(_RUBRIC_SEVERITIES)},
        "evidence": {"type": "string"},
    },
    "additionalProperties": False,
}

_RUBRIC_SCORE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "criteria",
        "passed",
        "failed",
        "total",
        "score_percent",
        "blocking_failures",
        "failed_criteria",
    ],
    "properties": {
        "criteria": {
            "type": "array",
            "items": _RUBRIC_CRITERION_OUTPUT_SCHEMA,
        },
        "passed": {"type": "number", "minimum": 0},
        "failed": {"type": "number", "minimum": 0},
        "total": {"type": "number", "minimum": 0},
        "score_percent": {"type": "number", "minimum": 0, "maximum": 100},
        "blocking_failures": {"type": "array", "items": {"type": "string"}},
        "failed_criteria": {"type": "array", "items": {"type": "string"}},
    },
    "additionalProperties": False,
}

_TASK_ITEM_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["title", "status", "priority"],
    "properties": {
        "title": {"type": "string"},
        "status": {"type": "string", "enum": list(_TASK_STATUSES)},
        "priority": {"type": "string", "enum": list(_TASK_PRIORITIES)},
        "owner": {"type": "string"},
        "due": {"type": "string"},
    },
    "additionalProperties": False,
}

_TASK_STATUS_COUNTS_OUTPUT_SCHEMA = {
    "type": "object",
    "required": list(_TASK_STATUSES),
    "properties": {
        "pending": {"type": "number", "minimum": 0},
        "in_progress": {"type": "number", "minimum": 0},
        "blocked": {"type": "number", "minimum": 0},
        "done": {"type": "number", "minimum": 0},
        "failed": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_TASK_LIST_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["items", "counts", "total"],
    "properties": {
        "items": {"type": "array", "items": _TASK_ITEM_OUTPUT_SCHEMA},
        "counts": _TASK_STATUS_COUNTS_OUTPUT_SCHEMA,
        "total": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_TASK_TRANSITION_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["previous_state", "event", "state"],
    "properties": {
        "previous_state": {"type": "string", "enum": list(TASK_STATES)},
        "event": {"type": "string", "enum": list(TASK_EVENTS)},
        "state": {"type": "string", "enum": list(TASK_STATES)},
    },
    "additionalProperties": False,
}


def _note(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    text = input_payload.get("text")
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    return {"text": text}


def _artifact(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    title = input_payload.get("title")
    kind = input_payload.get("kind")
    content = input_payload.get("content")
    artifact_format = input_payload.get("format", "markdown")
    tags = input_payload.get("tags", [])

    if not isinstance(title, str) or not title.strip():
        raise ValueError("title must be a non-empty string")
    if kind not in _ARTIFACT_KINDS:
        raise ValueError("kind must be report, plan, decision, data, or message")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("content must be a non-empty string")
    if artifact_format not in _ARTIFACT_FORMATS:
        raise ValueError("format must be markdown, plain_text, or json")
    if not isinstance(tags, list):
        raise ValueError("tags must be an array")

    normalized_title = title.strip()
    normalized_tags = []
    for index, tag in enumerate(tags):
        if not isinstance(tag, str):
            raise ValueError(f"tag {index} must be a string")
        normalized_tag = tag.strip()
        if normalized_tag:
            normalized_tags.append(normalized_tag)

    artifact_id = _artifact_id(normalized_title, str(kind), str(artifact_format), content)
    return {
        "artifact_id": artifact_id,
        "title": normalized_title,
        "kind": kind,
        "format": artifact_format,
        "content": content,
        "tags": normalized_tags,
        "bytes": len(content.encode("utf-8")),
    }


def _artifact_id(title: str, kind: str, artifact_format: str, content: str) -> str:
    digest = hashlib.sha256(
        "|".join([title, kind, artifact_format, content]).encode("utf-8")
    ).hexdigest()
    return f"artifact_{digest[:12]}"


def _decision_matrix(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    question = input_payload.get("question")
    criteria = input_payload.get("criteria")
    options = input_payload.get("options")

    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    if not isinstance(criteria, list) or not criteria:
        raise ValueError("criteria must be a non-empty array")
    if not isinstance(options, list) or len(options) < 2:
        raise ValueError("options must contain at least 2 item(s)")

    normalized_criteria = _normalize_decision_criteria(criteria)
    rankings = _rank_decision_options(options, normalized_criteria)
    return {
        "question": question.strip(),
        "criteria": normalized_criteria,
        "rankings": rankings,
        "winner": rankings[0]["name"],
    }


def _normalize_decision_criteria(criteria: list[Any]) -> list[Dict[str, Any]]:
    normalized = []
    for index, criterion in enumerate(criteria):
        if not isinstance(criterion, dict):
            raise ValueError(f"criterion {index} must be an object")
        name = criterion.get("name")
        weight = criterion.get("weight")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"criterion {index} name must be a non-empty string")
        if not _is_number(weight):
            raise ValueError(f"criterion {index} weight must be a number")
        normalized.append({"name": name.strip(), "weight": float(weight)})
    return normalized


def _rank_decision_options(
    options: list[Any],
    criteria: list[Dict[str, Any]],
) -> list[Dict[str, Any]]:
    scored_options = []
    for index, option in enumerate(options):
        if not isinstance(option, dict):
            raise ValueError(f"option {index} must be an object")
        name = option.get("name")
        scores = option.get("scores")
        rationale = option.get("rationale", "")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"option {index} name must be a non-empty string")
        if not isinstance(scores, list) or len(scores) != len(criteria):
            raise ValueError(f"option {index} scores must match the number of criteria")
        if not isinstance(rationale, str):
            raise ValueError(f"option {index} rationale must be a string")
        normalized_scores = []
        total = 0.0
        for score_index, score in enumerate(scores):
            if not _is_number(score):
                raise ValueError(f"option {index} score {score_index} must be a number")
            normalized_score = float(score)
            normalized_scores.append(normalized_score)
            total += normalized_score * float(criteria[score_index]["weight"])
        scored_options.append(
            {
                "name": name.strip(),
                "score": round(total, 4),
                "scores": normalized_scores,
                "rationale": rationale.strip(),
            }
        )

    ranked = sorted(scored_options, key=lambda item: (-item["score"], item["name"]))
    for index, option in enumerate(ranked, start=1):
        option["rank"] = index
    return [
        {
            "rank": option["rank"],
            "name": option["name"],
            "score": option["score"],
            "scores": option["scores"],
            "rationale": option["rationale"],
        }
        for option in ranked
    ]


def _transform_text(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    text = input_payload.get("text")
    mode = input_payload.get("mode")
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if mode == "uppercase":
        return {"text": text.upper()}
    if mode == "lowercase":
        return {"text": text.lower()}
    if mode == "reverse":
        return {"text": text[::-1]}
    if mode == "trim":
        return {"text": text.strip()}
    raise ValueError("mode must be uppercase, lowercase, reverse, or trim")


def _rubric_score(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    criteria = input_payload.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        raise ValueError("criteria must be a non-empty array")

    normalized_criteria = []
    failed_criteria = []
    blocking_failures = []
    passed_count = 0
    for index, criterion in enumerate(criteria):
        if not isinstance(criterion, dict):
            raise ValueError(f"criterion {index} must be an object")
        name = criterion.get("name")
        passed = criterion.get("passed")
        severity = criterion.get("severity", "normal")
        evidence = criterion.get("evidence", "")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"criterion {index} name must be a non-empty string")
        if not isinstance(passed, bool):
            raise ValueError(f"criterion {index} passed must be a boolean")
        if severity not in _RUBRIC_SEVERITIES:
            raise ValueError(f"criterion {index} severity must be low, normal, or blocking")
        if not isinstance(evidence, str):
            raise ValueError(f"criterion {index} evidence must be a string")

        normalized_name = name.strip()
        normalized = {
            "name": normalized_name,
            "passed": passed,
            "severity": severity,
            "evidence": evidence.strip(),
        }
        normalized_criteria.append(normalized)
        if passed:
            passed_count += 1
            continue
        failed_criteria.append(normalized_name)
        if severity == "blocking":
            blocking_failures.append(normalized_name)

    total = len(normalized_criteria)
    failed_count = total - passed_count
    return {
        "criteria": normalized_criteria,
        "passed": passed_count,
        "failed": failed_count,
        "total": total,
        "score_percent": round((passed_count / total) * 100, 2),
        "blocking_failures": blocking_failures,
        "failed_criteria": failed_criteria,
    }


def _task_list(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    items = input_payload.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items must be a non-empty array")

    normalized_items = []
    counts = {status: 0 for status in _TASK_STATUSES}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"item {index} must be an object")
        normalized = _normalize_task_item(item, index)
        normalized_items.append(normalized)
        counts[normalized["status"]] += 1
    return {
        "items": normalized_items,
        "counts": counts,
        "total": len(normalized_items),
    }


def _task_transition(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    state = input_payload.get("state")
    event = input_payload.get("event")
    if not isinstance(state, str):
        raise ValueError("state must be a string")
    if not isinstance(event, str):
        raise ValueError("event must be a string")
    return TaskStateMachine().transition(state, event)


def _normalize_task_item(item: Dict[str, Any], index: int) -> Dict[str, Any]:
    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"item {index} title must be a non-empty string")
    status = item.get("status", "pending")
    if status not in _TASK_STATUSES:
        raise ValueError(
            f"item {index} status must be pending, in_progress, blocked, done, or failed"
        )
    priority = item.get("priority", "normal")
    if priority not in _TASK_PRIORITIES:
        raise ValueError(f"item {index} priority must be low, normal, or high")

    normalized = {
        "title": title.strip(),
        "status": status,
        "priority": priority,
    }
    for optional_field in ["owner", "due"]:
        value = item.get(optional_field, "")
        if value == "":
            continue
        if not isinstance(value, str):
            raise ValueError(f"item {index} {optional_field} must be a string")
        normalized[optional_field] = value
    return normalized


def build_structured_tools() -> Dict[str, RuntimeToolSpec]:
    tools = {
        "artifact": RuntimeToolSpec(
            name="artifact",
            description=(
                "Record a structured artifact such as a report, plan, decision, data, or message."
            ),
            handler=_artifact,
            input_schema={
                "type": "object",
                "required": ["title", "kind", "content"],
                "properties": {
                    "title": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _SHORT_TEXT_MAX_LENGTH,
                    },
                    "kind": {
                        "type": "string",
                        "enum": list(_ARTIFACT_KINDS),
                    },
                    "content": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _LONG_TEXT_MAX_LENGTH,
                    },
                    "format": {
                        "type": "string",
                        "enum": list(_ARTIFACT_FORMATS),
                    },
                    "tags": {
                        "type": "array",
                        "maxItems": _TAGS_MAX_ITEMS,
                        "items": {"type": "string"},
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_ARTIFACT_OUTPUT_SCHEMA,
        ),
        "decision_matrix": RuntimeToolSpec(
            name="decision_matrix",
            description="Rank options with weighted criteria for structured decisions.",
            handler=_decision_matrix,
            input_schema={
                "type": "object",
                "required": ["question", "criteria", "options"],
                "properties": {
                    "question": {"type": "string"},
                    "criteria": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _DECISION_CRITERIA_MAX_ITEMS,
                        "items": {
                            "type": "object",
                            "required": ["name", "weight"],
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": _SHORT_TEXT_MAX_LENGTH,
                                },
                                "weight": {"type": "number", "minimum": 0},
                            },
                            "additionalProperties": False,
                        },
                    },
                    "options": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": _DECISION_OPTIONS_MAX_ITEMS,
                        "items": {
                            "type": "object",
                            "required": ["name", "scores"],
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": _SHORT_TEXT_MAX_LENGTH,
                                },
                                "scores": {
                                    "type": "array",
                                    "minItems": 1,
                                    "items": {"type": "number"},
                                },
                                "rationale": {"type": "string"},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_DECISION_MATRIX_OUTPUT_SCHEMA,
        ),
        "note": RuntimeToolSpec(
            name="note",
            description="Record a short note as an artifact observation.",
            handler=_note,
            input_schema={
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string", "maxLength": _LONG_TEXT_MAX_LENGTH}},
                "additionalProperties": False,
            },
            output_schema=_TEXT_OUTPUT_SCHEMA,
        ),
        "rubric_score": RuntimeToolSpec(
            name="rubric_score",
            description=(
                "Score a result against pass/fail rubric criteria and report blocking failures."
            ),
            handler=_rubric_score,
            input_schema={
                "type": "object",
                "required": ["criteria"],
                "properties": {
                    "criteria": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _RUBRIC_CRITERIA_MAX_ITEMS,
                        "items": {
                            "type": "object",
                            "required": ["name", "passed"],
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": _SHORT_TEXT_MAX_LENGTH,
                                },
                                "passed": {"type": "boolean"},
                                "severity": {
                                    "type": "string",
                                    "enum": list(_RUBRIC_SEVERITIES),
                                },
                                "evidence": {
                                    "type": "string",
                                    "maxLength": _LONG_TEXT_MAX_LENGTH,
                                },
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_RUBRIC_SCORE_OUTPUT_SCHEMA,
        ),
        "task_list": RuntimeToolSpec(
            name="task_list",
            description="Create a structured task list with normalized status counts.",
            handler=_task_list,
            input_schema={
                "type": "object",
                "required": ["items"],
                "properties": {
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _TASK_ITEMS_MAX_ITEMS,
                        "items": {
                            "type": "object",
                            "required": ["title"],
                            "properties": {
                                "title": {
                                    "type": "string",
                                    "minLength": 1,
                                    "maxLength": _TASK_TITLE_MAX_LENGTH,
                                },
                                "status": {
                                    "type": "string",
                                    "enum": list(_TASK_STATUSES),
                                },
                                "priority": {
                                    "type": "string",
                                    "enum": list(_TASK_PRIORITIES),
                                },
                                "owner": {"type": "string"},
                                "due": {"type": "string"},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_TASK_LIST_OUTPUT_SCHEMA,
        ),
        "task_transition": RuntimeToolSpec(
            name="task_transition",
            description=(
                "Advance one task through the runtime task lifecycle using a "
                "validated state-machine transition."
            ),
            handler=_task_transition,
            input_schema={
                "type": "object",
                "required": ["state", "event"],
                "properties": {
                    "state": {"type": "string", "enum": list(TASK_STATES)},
                    "event": {"type": "string", "enum": list(TASK_EVENTS)},
                },
                "additionalProperties": False,
            },
            output_schema=_TASK_TRANSITION_OUTPUT_SCHEMA,
        ),
        "transform_text": RuntimeToolSpec(
            name="transform_text",
            description="Transform text with uppercase, lowercase, reverse, or trim modes.",
            handler=_transform_text,
            input_schema={
                "type": "object",
                "required": ["text", "mode"],
                "properties": {
                    "text": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["uppercase", "lowercase", "reverse", "trim"],
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_TEXT_OUTPUT_SCHEMA,
        ),
    }
    return tools
