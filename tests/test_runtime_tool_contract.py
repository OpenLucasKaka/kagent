import time
from pathlib import Path

from kagent.runtime.policy import RuntimePolicy
from kagent.runtime.tools import (
    RuntimeToolSpec,
    default_runtime_tools,
    execute_runtime_tool,
    registered_runtime_tool_metadata,
)


def test_tool_facade_exports_the_supported_contract():
    assert RuntimeToolSpec.__name__ == "RuntimeToolSpec"
    assert callable(default_runtime_tools)
    assert callable(execute_runtime_tool)
    assert callable(registered_runtime_tool_metadata)


def test_production_callers_do_not_bypass_the_tool_facade():
    violations = []
    for path in Path("src/kagent").rglob("*.py"):
        if path == Path("src/kagent/runtime/tools.py"):
            continue
        if Path("src/kagent/runtime/_tools") in path.parents:
            continue
        if "kagent.runtime._tools" in path.read_text(encoding="utf-8"):
            violations.append(str(path))

    assert violations == []


def test_runtime_tool_does_not_abandon_slow_handler_after_deadline():
    side_effect_completed = False

    def slow_handler(_input_payload):
        nonlocal side_effect_completed
        time.sleep(0.05)
        side_effect_completed = True
        return {"text": "late"}

    registry = {
        "slow": RuntimeToolSpec(
            name="slow",
            description="slow tool",
            handler=slow_handler,
            timeout_seconds=0.01,
            output_schema={
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string"}},
                "additionalProperties": False,
            },
        )
    }

    observation = execute_runtime_tool(
        registry,
        "slow",
        {},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output == {"text": "late"}
    assert side_effect_completed is True
    assert float(observation.duration_seconds) >= 0.05


def test_runtime_tool_maps_handler_timeout_after_handler_stops():
    def timeout_handler(_input_payload):
        raise TimeoutError("provider deadline exceeded")

    registry = {
        "slow": RuntimeToolSpec(
            name="slow",
            description="slow tool",
            handler=timeout_handler,
            timeout_seconds=0.01,
        )
    }

    observation = execute_runtime_tool(
        registry,
        "slow",
        {},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "tool_execution_timeout"
    assert observation.error == "provider deadline exceeded"


def test_runtime_tool_observation_includes_timing_metadata():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "note",
        {"text": "timed"},
        action_id="step-1",
    ).to_dict()

    assert observation["started_at"].endswith("+00:00")
    assert observation["completed_at"].endswith("+00:00")
    assert float(observation["duration_seconds"]) >= 0
    assert observation["duration_seconds"].count(".") == 1
    assert len(observation["duration_seconds"].split(".")[1]) == 4


def test_runtime_tool_specs_expose_input_schemas_for_planning():
    tools = default_runtime_tools()

    assert tools["apply_patch"].input_schema == {
        "type": "object",
        "required": ["patch"],
        "properties": {"patch": {"type": "string", "minLength": 1, "maxLength": 20000}},
        "additionalProperties": False,
    }
    assert tools["artifact"].input_schema == {
        "type": "object",
        "required": ["title", "kind", "content"],
        "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 200},
            "kind": {
                "type": "string",
                "enum": ["report", "plan", "decision", "data", "message"],
            },
            "content": {"type": "string", "minLength": 1, "maxLength": 20000},
            "format": {
                "type": "string",
                "enum": ["markdown", "plain_text", "json"],
            },
            "tags": {"type": "array", "maxItems": 20, "items": {"type": "string"}},
        },
        "additionalProperties": False,
    }
    assert tools["note"].input_schema == {
        "type": "object",
        "required": ["text"],
        "properties": {"text": {"type": "string", "maxLength": 20000}},
        "additionalProperties": False,
    }
    assert tools["decision_matrix"].input_schema["required"] == [
        "question",
        "criteria",
        "options",
    ]
    assert tools["decision_matrix"].input_schema["properties"]["criteria"]["items"]["properties"][
        "name"
    ] == {"type": "string", "minLength": 1, "maxLength": 200}
    assert tools["decision_matrix"].input_schema["properties"]["criteria"]["items"]["properties"][
        "weight"
    ] == {"type": "number", "minimum": 0}
    assert tools["decision_matrix"].input_schema["properties"]["criteria"]["maxItems"] == 20
    assert tools["decision_matrix"].input_schema["properties"]["options"]["maxItems"] == 50
    assert tools["open_url"].input_schema == {
        "type": "object",
        "required": ["url"],
        "properties": {"url": {"type": "string", "minLength": 1, "maxLength": 2048}},
        "additionalProperties": False,
    }
    assert tools["open_app"].input_schema == {
        "type": "object",
        "required": ["application"],
        "properties": {"application": {"type": "string", "minLength": 1, "maxLength": 120}},
        "additionalProperties": False,
    }
    assert tools["transform_text"].input_schema["required"] == ["text", "mode"]
    assert tools["transform_text"].input_schema["properties"]["mode"]["enum"] == [
        "uppercase",
        "lowercase",
        "reverse",
        "trim",
    ]
    assert tools["task_list"].input_schema["required"] == ["items"]
    assert tools["task_list"].input_schema["properties"]["items"]["items"]["properties"][
        "title"
    ] == {"type": "string", "minLength": 1, "maxLength": 500}
    assert tools["task_list"].input_schema["properties"]["items"]["maxItems"] == 200


def test_runtime_tool_specs_expose_output_schemas_for_planning_and_clients():
    tools = default_runtime_tools()

    assert tools["apply_patch"].output_schema["required"] == [
        "changed_files",
        "file_count",
    ]
    assert tools["apply_patch"].output_schema["properties"]["changed_files"]["items"]["properties"][
        "operation"
    ]["enum"] == ["add", "update", "delete", "move"]
    assert tools["apply_patch"].output_schema["properties"]["changed_files"]["items"]["properties"][
        "previous_path"
    ] == {"type": "string"}
    assert tools["artifact"].output_schema == {
        "type": "object",
        "required": ["artifact_id", "title", "kind", "format", "content", "tags", "bytes"],
        "properties": {
            "artifact_id": {"type": "string"},
            "title": {"type": "string"},
            "kind": {"type": "string", "enum": ["report", "plan", "decision", "data", "message"]},
            "format": {"type": "string", "enum": ["markdown", "plain_text", "json"]},
            "content": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "bytes": {"type": "number", "minimum": 0},
        },
        "additionalProperties": False,
    }
    assert tools["note"].output_schema == {
        "type": "object",
        "required": ["text"],
        "properties": {"text": {"type": "string"}},
        "additionalProperties": False,
    }
    assert tools["open_url"].output_schema == {
        "type": "object",
        "required": ["url", "opened", "application", "command"],
        "properties": {
            "url": {"type": "string"},
            "opened": {"type": "boolean"},
            "application": {"type": "string"},
            "command": {"type": "string"},
        },
        "additionalProperties": False,
    }
    assert tools["open_app"].output_schema == {
        "type": "object",
        "required": ["application", "opened", "command"],
        "properties": {
            "application": {"type": "string"},
            "opened": {"type": "boolean"},
            "command": {"type": "string"},
        },
        "additionalProperties": False,
    }
    assert tools["transform_text"].output_schema == tools["note"].output_schema
    assert tools["decision_matrix"].output_schema["required"] == [
        "question",
        "criteria",
        "rankings",
        "winner",
    ]
    assert tools["rubric_score"].output_schema["properties"]["score_percent"] == {
        "type": "number",
        "minimum": 0,
        "maximum": 100,
    }
    assert tools["task_list"].output_schema["properties"]["counts"]["properties"] == {
        "pending": {"type": "number", "minimum": 0},
        "in_progress": {"type": "number", "minimum": 0},
        "blocked": {"type": "number", "minimum": 0},
        "done": {"type": "number", "minimum": 0},
        "failed": {"type": "number", "minimum": 0},
    }


def test_runtime_tool_rejects_string_shorter_than_schema_min_length():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
            handler=lambda input_payload: {"text": input_payload["text"]},
            input_schema={
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string", "minLength": 2}},
                "additionalProperties": False,
            },
        )
    }

    observation = execute_runtime_tool(
        registry,
        "custom",
        {"text": "x"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.text must contain at least 2 character(s)" in observation.error


def test_runtime_tool_rejects_string_longer_than_schema_max_length():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
            handler=lambda input_payload: {"text": input_payload["text"]},
            input_schema={
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string", "maxLength": 3}},
                "additionalProperties": False,
            },
        )
    }

    observation = execute_runtime_tool(
        registry,
        "custom",
        {"text": "abcd"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.text must contain at most 3 character(s)" in observation.error


def test_runtime_tool_rejects_array_longer_than_schema_max_items():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
            handler=lambda input_payload: {"items": input_payload["items"]},
            input_schema={
                "type": "object",
                "required": ["items"],
                "properties": {
                    "items": {
                        "type": "array",
                        "maxItems": 2,
                        "items": {"type": "string"},
                    }
                },
                "additionalProperties": False,
            },
        )
    }

    observation = execute_runtime_tool(
        registry,
        "custom",
        {"items": ["one", "two", "three"]},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.items must contain at most 2 item(s)" in observation.error


def test_runtime_tool_rejects_number_outside_schema_bounds():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
            handler=lambda input_payload: {"score": input_payload["score"]},
            input_schema={
                "type": "object",
                "required": ["score"],
                "properties": {"score": {"type": "number", "minimum": 0, "maximum": 5}},
                "additionalProperties": False,
            },
        )
    }

    low_observation = execute_runtime_tool(
        registry,
        "custom",
        {"score": -1},
        action_id="step-1",
    )
    high_observation = execute_runtime_tool(
        registry,
        "custom",
        {"score": 6},
        action_id="step-2",
    )

    assert low_observation.status == "failed"
    assert low_observation.error_code == "invalid_tool_input"
    assert "input.score must be at least 0" in low_observation.error
    assert high_observation.status == "failed"
    assert high_observation.error_code == "invalid_tool_input"
    assert "input.score must be at most 5" in high_observation.error


def test_runtime_tool_rejects_non_boolean_for_boolean_schema():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
            handler=lambda input_payload: {"approved": input_payload["approved"]},
            input_schema={
                "type": "object",
                "required": ["approved"],
                "properties": {"approved": {"type": "boolean"}},
                "additionalProperties": False,
            },
        )
    }

    observation = execute_runtime_tool(
        registry,
        "custom",
        {"approved": "true"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "input.approved must be a boolean" in observation.error


def test_runtime_tool_rejects_handler_output_that_violates_output_schema():
    registry = {
        "custom": RuntimeToolSpec(
            name="custom",
            description="custom tool",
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
    }

    observation = execute_runtime_tool(
        registry,
        "custom",
        {"text": "hello"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_output"
    assert "output.text is required" in observation.error
    assert observation.output == {}


def test_registered_runtime_tool_metadata_includes_input_schemas():
    metadata = registered_runtime_tool_metadata()
    by_name = {item["name"]: item for item in metadata}

    assert sorted(by_name) == [
        "apply_patch",
        "artifact",
        "decision_matrix",
        "delegate_task",
        "http_request",
        "list_files",
        "note",
        "open_app",
        "open_url",
        "patch_history",
        "read_file",
        "revert_patch",
        "rubric_score",
        "shell_command",
        "skill_get",
        "skill_list",
        "task_list",
        "task_transition",
        "transform_text",
        "workspace_diff",
        "workspace_history",
        "workspace_list",
        "workspace_read",
        "workspace_restore",
        "workspace_search",
        "workspace_write",
    ]
    assert len(metadata) == 26
    assert by_name["apply_patch"]["approval_required_by_default"] == "false"
    assert "*** Add File:" in metadata[0]["description"]
    assert by_name["apply_patch"]["timeout_seconds"] == "30.0"
    assert by_name["apply_patch"]["input_schema"]["required"] == ["patch"]
    assert by_name["apply_patch"]["output_schema"]["required"] == [
        "changed_files",
        "file_count",
    ]
    assert by_name["apply_patch"]["output_schema"]["properties"]["changed_files"]["items"][
        "properties"
    ]["operation"]["enum"] == ["add", "update", "delete", "move"]
    assert by_name["apply_patch"]["output_schema"]["properties"]["changed_files"]["items"][
        "properties"
    ]["previous_path"] == {"type": "string"}
    assert by_name["patch_history"]["approval_required_by_default"] == "false"
    assert by_name["patch_history"]["output_schema"]["required"] == [
        "checkpoints",
        "checkpoint_count",
    ]
    assert by_name["revert_patch"]["approval_required_by_default"] == "true"
    assert by_name["revert_patch"]["input_schema"]["required"] == [
        "checkpoint_id",
        "paths",
    ]
    assert by_name["artifact"]["approval_required_by_default"] == "false"
    assert by_name["artifact"]["timeout_seconds"] == "30.0"
    assert by_name["artifact"]["input_schema"]["required"] == [
        "title",
        "kind",
        "content",
    ]
    assert by_name["artifact"]["output_schema"]["required"] == [
        "artifact_id",
        "title",
        "kind",
        "format",
        "content",
        "tags",
        "bytes",
    ]
    assert by_name["workspace_write"]["approval_required_by_default"] == "false"
    assert by_name["workspace_write"]["input_schema"]["required"] == [
        "kind",
        "path",
        "content",
    ]
    assert by_name["workspace_write"]["output_schema"]["required"] == [
        "kind",
        "path",
        "bytes",
        "sha256",
        "created_at",
        "updated_at",
        "metadata",
    ]
    assert by_name["workspace_history"]["approval_required_by_default"] == "false"
    assert by_name["workspace_history"]["input_schema"]["required"] == ["kind", "path"]
    assert by_name["workspace_diff"]["approval_required_by_default"] == "false"
    assert by_name["workspace_diff"]["input_schema"]["required"] == ["kind", "path"]
    assert by_name["workspace_diff"]["output_schema"]["required"] == [
        "kind",
        "path",
        "revision_id",
        "from_sha256",
        "to_sha256",
        "diff",
        "bytes",
        "truncated",
    ]
    assert by_name["workspace_restore"]["approval_required_by_default"] == "true"
    assert by_name["workspace_restore"]["input_schema"]["required"] == [
        "kind",
        "path",
        "revision_id",
        "expected_current_sha256",
        "expected_revision_sha256",
    ]
    assert by_name["workspace_read"]["approval_required_by_default"] == "false"
    assert by_name["workspace_read"]["input_schema"]["required"] == ["kind", "path"]
    assert by_name["workspace_list"]["approval_required_by_default"] == "false"
    assert by_name["workspace_list"]["input_schema"]["required"] == ["kind"]
    assert by_name["workspace_search"]["approval_required_by_default"] == "false"
    assert by_name["workspace_search"]["input_schema"]["required"] == ["kind", "query"]
    assert by_name["workspace_search"]["output_schema"]["required"] == [
        "kind",
        "root",
        "query",
        "matches",
        "match_count",
        "truncated",
    ]
    assert by_name["decision_matrix"]["input_schema"]["required"] == [
        "question",
        "criteria",
        "options",
    ]
    assert by_name["delegate_task"]["approval_required_by_default"] == "false"
    assert by_name["delegate_task"]["input_schema"]["required"] == ["goal"]
    assert by_name["delegate_task"]["output_schema"]["required"] == [
        "child_run_id",
        "status",
        "answer",
        "error_code",
        "child_iteration_count",
        "child_observation_count",
    ]
    assert by_name["skill_get"]["approval_required_by_default"] == "false"
    assert by_name["skill_get"]["input_schema"]["required"] == ["name"]
    assert by_name["skill_list"]["approval_required_by_default"] == "false"
    assert by_name["skill_list"]["output_schema"]["required"] == [
        "skills",
        "skill_count",
    ]
    assert by_name["task_transition"]["approval_required_by_default"] == "false"
    assert by_name["task_transition"]["input_schema"]["required"] == [
        "state",
        "event",
    ]
    assert "failed" in by_name["task_transition"]["input_schema"]["properties"]["state"]["enum"]
    assert "fail" in by_name["task_transition"]["input_schema"]["properties"]["event"]["enum"]
    assert by_name["decision_matrix"]["output_schema"]["required"] == [
        "question",
        "criteria",
        "rankings",
        "winner",
    ]
    assert by_name["http_request"]["approval_required_by_default"] == "true"
    assert by_name["http_request"]["input_schema"]["required"] == ["url"]
    assert by_name["http_request"]["output_schema"]["required"] == [
        "url",
        "status_code",
        "content_type",
        "body_text",
        "bytes",
        "truncated",
    ]
    assert by_name["list_files"]["approval_required_by_default"] == "false"
    assert by_name["list_files"]["output_schema"]["required"] == [
        "root",
        "entries",
        "file_count",
        "truncated",
    ]
    assert by_name["note"]["approval_required_by_default"] == "false"
    assert by_name["note"]["input_schema"]["required"] == ["text"]
    assert by_name["note"]["output_schema"]["required"] == ["text"]
    assert by_name["open_app"]["approval_required_by_default"] == "true"
    assert by_name["open_app"]["input_schema"]["required"] == ["application"]
    assert by_name["open_app"]["output_schema"]["required"] == [
        "application",
        "opened",
        "command",
    ]
    assert by_name["open_url"]["approval_required_by_default"] == "true"
    assert by_name["open_url"]["input_schema"]["required"] == ["url"]
    assert by_name["open_url"]["output_schema"]["required"] == [
        "url",
        "opened",
        "application",
        "command",
    ]
    assert by_name["read_file"]["approval_required_by_default"] == "false"
    assert by_name["read_file"]["input_schema"]["required"] == ["path"]
    assert by_name["read_file"]["output_schema"]["required"] == [
        "path",
        "content",
        "bytes",
        "truncated",
        "sha256",
    ]
    assert by_name["rubric_score"]["input_schema"]["required"] == ["criteria"]
    assert by_name["shell_command"]["approval_required_by_default"] == "true"
    assert by_name["shell_command"]["input_schema"]["required"] == ["command"]
    assert by_name["shell_command"]["output_schema"]["required"] == [
        "command",
        "cwd",
        "sandbox",
        "exit_code",
        "stdout",
        "stderr",
        "duration_seconds",
        "timed_out",
        "truncated",
    ]
    assert by_name["shell_command"]["output_schema"]["properties"]["sandbox"]["required"] == [
        "enabled",
        "backend",
        "enforced",
        "filesystem",
        "network",
        "env_policy",
    ]
    assert by_name["rubric_score"]["output_schema"]["required"] == [
        "criteria",
        "passed",
        "failed",
        "total",
        "score_percent",
        "blocking_failures",
        "failed_criteria",
    ]
    assert by_name["task_list"]["input_schema"]["required"] == ["items"]
    assert by_name["task_list"]["output_schema"]["required"] == [
        "items",
        "counts",
        "total",
    ]
    assert by_name["transform_text"]["input_schema"]["properties"]["mode"]["enum"] == [
        "uppercase",
        "lowercase",
        "reverse",
        "trim",
    ]
    assert by_name["transform_text"]["output_schema"]["required"] == ["text"]


def test_runtime_tool_rejects_input_properties_not_declared_in_schema():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "note",
        {"text": "ok", "extra": "nope"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "extra" in observation.error


def test_runtime_tool_rejects_nested_properties_not_declared_in_schema():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "task_list",
        {"items": [{"title": "Plan", "unknown": "nope"}]},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "unknown" in observation.error


def test_unknown_runtime_tool_returns_structured_error():
    observation = execute_runtime_tool(
        default_runtime_tools(),
        "missing_tool",
        {},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "tool_not_found"


def test_policy_blocks_disallowed_tool_before_execution():
    decision = RuntimePolicy(allowed_tools={"note"}).authorize(
        "http_request",
        {"url": "http://x"},
    )

    assert decision.status == "denied"
    assert decision.reason == "tool_not_allowed"


def test_policy_allows_registered_tool():
    decision = RuntimePolicy(allowed_tools={"note"}).authorize("note", {"text": "ok"})

    assert decision.status == "allowed"
    assert decision.reason == ""


def test_default_policy_allows_task_list_tool():
    decision = RuntimePolicy().authorize("task_list", {"items": [{"title": "Plan"}]})

    assert decision.status == "allowed"


def test_default_policy_requires_approval_for_open_url_tool():
    decision = RuntimePolicy().authorize("open_url", {"url": "https://github.com"})

    assert decision.status == "denied"
    assert decision.reason == "tool_not_allowed"


def test_default_policy_requires_approval_for_open_app_tool():
    decision = RuntimePolicy().authorize("open_app", {"application": "Google Chrome"})

    assert decision.status == "denied"
    assert decision.reason == "tool_not_allowed"


def test_default_policy_allows_workspace_read_tools():
    policy = RuntimePolicy()

    assert policy.authorize("read_file", {"path": "README.md"}).status == "allowed"
    assert policy.authorize("list_files", {"path": "."}).status == "allowed"
    assert (
        policy.authorize(
            "workspace_write",
            {"kind": "reports", "path": "x.md", "content": "x"},
        ).status
        == "allowed"
    )
    assert policy.authorize("delegate_task", {"goal": "summarize risks"}).status == "allowed"
    assert policy.authorize("skill_list", {}).status == "allowed"
    assert policy.authorize("skill_get", {"name": "briefing"}).status == "allowed"
    assert (
        policy.authorize("task_transition", {"state": "pending", "event": "start"}).status
        == "allowed"
    )
    assert (
        policy.authorize("workspace_read", {"kind": "reports", "path": "x.md"}).status == "allowed"
    )
    assert (
        policy.authorize("workspace_history", {"kind": "reports", "path": "x.md"}).status
        == "allowed"
    )
    assert (
        policy.authorize("workspace_diff", {"kind": "reports", "path": "x.md"}).status == "allowed"
    )
    assert (
        policy.authorize(
            "workspace_restore",
            {
                "kind": "reports",
                "path": "x.md",
                "revision_id": "revision",
                "expected_current_sha256": "a" * 64,
                "expected_revision_sha256": "b" * 64,
            },
        ).status
        == "denied"
    )
    assert policy.authorize("workspace_list", {"kind": "reports"}).status == "allowed"
    assert (
        policy.authorize("workspace_search", {"kind": "reports", "query": "risk"}).status
        == "allowed"
    )


def test_default_policy_gates_shell_command_tool():
    decision = RuntimePolicy().authorize("shell_command", {"command": "pwd"})

    assert decision.status == "denied"
    assert decision.reason == "tool_not_allowed"


def test_default_policy_allows_artifact_tool():
    decision = RuntimePolicy().authorize(
        "artifact",
        {"title": "Report", "kind": "report", "content": "Ready"},
    )

    assert decision.status == "allowed"


def test_default_policy_allows_decision_matrix_tool():
    decision = RuntimePolicy().authorize(
        "decision_matrix",
        {
            "question": "Pick",
            "criteria": [{"name": "impact", "weight": 1.0}],
            "options": [{"name": "A", "scores": [1]}, {"name": "B", "scores": [2]}],
        },
    )

    assert decision.status == "allowed"
