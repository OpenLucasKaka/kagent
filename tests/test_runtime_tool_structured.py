

from kagent.runtime.tools import (
    default_runtime_tools,
    execute_runtime_tool,
)


def test_note_tool_returns_structured_observation():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "note",
        {"text": "remember this"},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.tool == "note"
    assert observation.action_id == "step-1"
    assert observation.output == {"text": "remember this"}


def test_decision_matrix_tool_rejects_negative_weight_via_schema():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "decision_matrix",
        {
            "question": "Pick launch path",
            "criteria": [{"name": "impact", "weight": -0.1}],
            "options": [
                {"name": "A", "scores": [1]},
                {"name": "B", "scores": [2]},
            ],
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.criteria[0].weight must be at least 0" in observation.error


def test_transform_text_tool_supports_uppercase_mode():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "transform_text",
        {"text": "Agent Runtime", "mode": "uppercase"},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {"text": "AGENT RUNTIME"}


def test_artifact_tool_records_structured_artifact_observation():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "artifact",
        {
            "title": " Launch plan ",
            "kind": "plan",
            "content": "# Ship\nDo the rollout.",
            "format": "markdown",
            "tags": [" release ", "", "ops"],
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {
        "artifact_id": "artifact_edbaf40bdeab",
        "title": "Launch plan",
        "kind": "plan",
        "format": "markdown",
        "content": "# Ship\nDo the rollout.",
        "tags": ["release", "ops"],
        "bytes": 22,
    }


def test_artifact_tool_rejects_blank_content():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "artifact",
        {"title": "Empty", "kind": "report", "content": "   "},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "content" in observation.error


def test_decision_matrix_tool_ranks_options_by_weighted_score():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "decision_matrix",
        {
            "question": "Pick launch path",
            "criteria": [
                {"name": "impact", "weight": 0.7},
                {"name": "confidence", "weight": 0.3},
            ],
            "options": [
                {
                    "name": "Manual rollout",
                    "scores": [3, 4],
                    "rationale": "Simple but slower.",
                },
                {
                    "name": "Automated rollout",
                    "scores": [4, 4],
                    "rationale": "More leverage with same confidence.",
                },
            ],
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {
        "question": "Pick launch path",
        "criteria": [
            {"name": "impact", "weight": 0.7},
            {"name": "confidence", "weight": 0.3},
        ],
        "rankings": [
            {
                "rank": 1,
                "name": "Automated rollout",
                "score": 4.0,
                "scores": [4.0, 4.0],
                "rationale": "More leverage with same confidence.",
            },
            {
                "rank": 2,
                "name": "Manual rollout",
                "score": 3.3,
                "scores": [3.0, 4.0],
                "rationale": "Simple but slower.",
            },
        ],
        "winner": "Automated rollout",
    }


def test_decision_matrix_tool_rejects_non_numeric_weight():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "decision_matrix",
        {
            "question": "Pick launch path",
            "criteria": [{"name": "impact", "weight": "high"}],
            "options": [
                {"name": "A", "scores": [1]},
                {"name": "B", "scores": [2]},
            ],
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.criteria[0].weight must be a number" in observation.error


def test_rubric_score_tool_summarizes_passed_criteria():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "rubric_score",
        {
            "criteria": [
                {
                    "name": "Executable",
                    "passed": True,
                    "evidence": "runtime/run returns done",
                },
                {
                    "name": "Documented",
                    "passed": False,
                    "severity": "blocking",
                    "evidence": "missing operator docs",
                },
            ]
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {
        "criteria": [
            {
                "name": "Executable",
                "passed": True,
                "severity": "normal",
                "evidence": "runtime/run returns done",
            },
            {
                "name": "Documented",
                "passed": False,
                "severity": "blocking",
                "evidence": "missing operator docs",
            },
        ],
        "passed": 1,
        "failed": 1,
        "total": 2,
        "score_percent": 50.0,
        "blocking_failures": ["Documented"],
        "failed_criteria": ["Documented"],
    }


def test_task_list_tool_normalizes_items_and_counts_statuses():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "task_list",
        {
            "items": [
                {"title": "Clarify goal", "priority": "high"},
                {"title": "Ship runbook", "status": "done", "owner": "ops"},
            ]
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {
        "items": [
            {
                "title": "Clarify goal",
                "status": "pending",
                "priority": "high",
            },
            {
                "title": "Ship runbook",
                "status": "done",
                "priority": "normal",
                "owner": "ops",
            },
        ],
        "counts": {
            "pending": 1,
            "in_progress": 0,
            "blocked": 0,
            "done": 1,
            "failed": 0,
        },
        "total": 2,
    }


def test_task_list_tool_accepts_failed_status():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "task_list",
        {
            "items": [
                {"title": "Collect logs", "status": "failed", "priority": "high"},
            ]
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output["items"][0]["status"] == "failed"
    assert observation.output["counts"] == {
        "pending": 0,
        "in_progress": 0,
        "blocked": 0,
        "done": 0,
        "failed": 1,
    }


def test_task_list_tool_rejects_invalid_status():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "task_list",
        {"items": [{"title": "bad", "status": "later"}]},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "status" in observation.error
