

from kagent.runtime.tools import (
    default_runtime_tools,
    execute_runtime_tool,
)


def test_workspace_tools_write_read_list_search_and_history_virtual_assets(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("KAGENT_RUNTIME_WORKSPACE_DIR", str(tmp_path / "runtime-assets"))

    written = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {
            "kind": "reports",
            "path": "pilot/summary.md",
            "content": "# Summary\n\nready\n",
            "metadata": {"run_id": "run-123"},
        },
        action_id="step-1",
    )
    read = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_read",
        {"kind": "reports", "path": "pilot/summary.md"},
        action_id="step-2",
    )
    listed = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_list",
        {"kind": "reports", "max_depth": 2},
        action_id="step-3",
    )
    searched = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_search",
        {"kind": "reports", "query": "ready", "max_depth": 2},
        action_id="step-4",
    )
    execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {
            "kind": "reports",
            "path": "pilot/summary.md",
            "content": "# Summary\n\nready v2\n",
        },
        action_id="step-5",
    )
    history = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_history",
        {"kind": "reports", "path": "pilot/summary.md"},
        action_id="step-6",
    )

    assert written.status == "ok"
    assert written.output["kind"] == "reports"
    assert written.output["path"] == "pilot/summary.md"
    assert written.output["metadata"] == {"run_id": "run-123"}
    assert read.status == "ok"
    assert read.output["content"] == "# Summary\n\nready\n"
    assert listed.status == "ok"
    assert listed.output["entries"][0]["path"] == "pilot"
    assert listed.output["entries"][1]["path"] == "pilot/summary.md"
    assert searched.status == "ok"
    assert searched.output["matches"][0]["path"] == "pilot/summary.md"
    assert searched.output["matches"][0]["line"] == "ready"
    assert history.status == "ok"
    assert history.output["revision_count"] == 1
    assert history.output["revisions"][0]["content"] == "# Summary\n\nready\n"


def test_workspace_diff_tool_compares_latest_revision_with_current_asset(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("KAGENT_RUNTIME_WORKSPACE_DIR", str(tmp_path / "runtime-assets"))
    execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {
            "kind": "reports",
            "path": "pilot/summary.md",
            "content": "# Summary\n\nready\n",
        },
        action_id="step-1",
    )
    current = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {
            "kind": "reports",
            "path": "pilot/summary.md",
            "content": "# Summary\n\nready v2\n",
        },
        action_id="step-2",
    )

    diff = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_diff",
        {"kind": "reports", "path": "pilot/summary.md", "context_lines": 1},
        action_id="step-3",
    )

    assert diff.status == "ok"
    assert diff.output["kind"] == "reports"
    assert diff.output["path"] == "pilot/summary.md"
    assert diff.output["to_sha256"] == current.output["sha256"]
    assert "-ready" in diff.output["diff"]
    assert "+ready v2" in diff.output["diff"]
    assert diff.output["truncated"] is False


def test_workspace_restore_tool_requires_reviewed_current_sha(tmp_path, monkeypatch):
    monkeypatch.setenv("KAGENT_RUNTIME_WORKSPACE_DIR", str(tmp_path / "runtime-assets"))
    execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {"kind": "reports", "path": "plan.md", "content": "version one\n"},
        action_id="step-1",
    )
    current = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {"kind": "reports", "path": "plan.md", "content": "version two\n"},
        action_id="step-2",
    )
    history = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_history",
        {"kind": "reports", "path": "plan.md"},
        action_id="step-3",
    )

    restored = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_restore",
        {
            "kind": "reports",
            "path": "plan.md",
            "revision_id": history.output["revisions"][0]["revision_id"],
            "expected_current_sha256": current.output["sha256"],
            "expected_revision_sha256": history.output["revisions"][0]["sha256"],
        },
        action_id="step-4",
    )

    assert restored.status == "ok"
    assert restored.output["path"] == "plan.md"
    assert restored.output["previous_sha256"] == current.output["sha256"]
    assert (tmp_path / "runtime-assets" / "reports" / "plan.md").read_text() == ("version one\n")


def test_workspace_tools_reject_virtual_directory_escape(tmp_path, monkeypatch):
    monkeypatch.setenv("KAGENT_RUNTIME_WORKSPACE_DIR", str(tmp_path / "runtime-assets"))

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "workspace_write",
        {"kind": "reports", "path": "../escape.md", "content": "no"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path must stay inside the virtual directory" in observation.error
