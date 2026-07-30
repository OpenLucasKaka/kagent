
import pytest

import kagent.runtime.patch_checkpoints as patch_checkpoints
from kagent.runtime import file_transaction
from kagent.runtime.patch_checkpoints import PatchCheckpointStore
from kagent.runtime.tools import (
    default_runtime_tools,
    execute_runtime_tool,
)


@pytest.fixture(autouse=True)
def isolate_patch_checkpoint_state(tmp_path, monkeypatch):
    monkeypatch.setenv("KAGENT_PATCH_STATE_DIR", str(tmp_path / "patch-state"))


def test_patch_checkpoint_store_defaults_to_kagent_home_after_migration(
    tmp_path,
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(
        patch_checkpoints,
        "migrate_legacy_kagent_state",
        lambda env: calls.append(env),
        raising=False,
    )
    env = {"HOME": str(tmp_path)}

    store = PatchCheckpointStore.from_environment(env)

    assert store.state_root == tmp_path / ".kagent" / "state" / "patches"
    assert calls == [env]


def test_patch_checkpoint_store_explicit_override_skips_migration(
    tmp_path,
    monkeypatch,
):
    explicit = tmp_path / "patch-state"
    monkeypatch.setattr(
        patch_checkpoints,
        "migrate_legacy_kagent_state",
        lambda env: (_ for _ in ()).throw(AssertionError("migration called")),
        raising=False,
    )

    store = PatchCheckpointStore.from_environment({"KAGENT_PATCH_STATE_DIR": str(explicit)})

    assert store.state_root == explicit


def test_read_file_tool_reads_text_file_inside_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "docs" / "brief.md"
    target.parent.mkdir()
    target.write_text("# Brief\n\nready\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "read_file",
        {"path": "docs/brief.md"},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output["path"] == "docs/brief.md"
    assert observation.output["content"] == "# Brief\n\nready\n"
    assert observation.output["bytes"] == len("# Brief\n\nready\n".encode("utf-8"))
    assert observation.output["truncated"] is False
    assert len(observation.output["sha256"]) == 64


def test_read_file_tool_truncates_large_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "large.txt"
    target.write_text("abcdef", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "read_file",
        {"path": "large.txt", "max_bytes": 3},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output["content"] == "abc"
    assert observation.output["bytes"] == 3
    assert observation.output["truncated"] is True


def test_read_file_tool_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("secret\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "read_file",
        {"path": "../outside-secret.txt"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path must stay inside the workspace" in observation.error


def test_read_file_tool_rejects_symlink_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "target.md"
    target.write_text("safe target\n", encoding="utf-8")
    (tmp_path / "target-link.md").symlink_to(target)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "read_file",
        {"path": "target-link.md"},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert observation.error == "path must not be a symlink"


def test_list_files_tool_lists_workspace_entries(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "brief.md").write_text("ready\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("hello\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "list_files",
        {"path": ".", "max_depth": 2},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output["root"] == "."
    assert observation.output["truncated"] is False
    assert observation.output["file_count"] == 3
    assert observation.output["entries"] == [
        {"path": "README.md", "type": "file", "bytes": 6},
        {"path": "docs", "type": "directory", "bytes": 0},
        {"path": "docs/brief.md", "type": "file", "bytes": 6},
    ]


def test_list_files_tool_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "list_files",
        {"path": ".."},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path must stay inside the workspace" in observation.error


def test_list_files_tool_skips_symlinks_to_avoid_external_metadata_leaks(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("secret bytes outside workspace\n", encoding="utf-8")
    (tmp_path / "safe.md").write_text("safe\n", encoding="utf-8")
    (tmp_path / "outside-link").symlink_to(outside)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "list_files",
        {"path": ".", "max_depth": 1},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert observation.output["entries"] == [{"path": "safe.md", "type": "file", "bytes": 5}]


def test_apply_patch_tool_adds_file_inside_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Add File: docs/pilot.md\n"
                "+# 试运行计划\n"
                "+\n"
                "+第一版。\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    created = tmp_path / "docs" / "pilot.md"
    assert observation.status == "ok"
    assert created.read_text(encoding="utf-8") == "# 试运行计划\n\n第一版。\n"
    assert observation.output["file_count"] == 1
    assert observation.output["changed_files"][0]["path"] == "docs/pilot.md"
    assert observation.output["changed_files"][0]["operation"] == "add"
    assert observation.output["changed_files"][0]["bytes"] == len(
        "# 试运行计划\n\n第一版。\n".encode("utf-8")
    )
    assert len(observation.output["changed_files"][0]["sha256"]) == 64


def test_apply_patch_tool_accepts_add_file_content_without_plus_prefix(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Add File: example.md\n"
                "# 示例 Markdown 文件\n"
                "\n"
                "这是模型生成的普通 markdown 内容。\n"
                "\n"
                "```python\n"
                'print("hello")\n'
                "```\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert (tmp_path / "example.md").read_text(encoding="utf-8") == (
        "# 示例 Markdown 文件\n\n"
        "这是模型生成的普通 markdown 内容。\n\n"
        "```python\n"
        'print("hello")\n'
        "```\n"
    )


def test_apply_patch_tool_updates_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "notes.md"
    target.write_text("# Notes\n\nold line\nkeep me\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: notes.md\n"
                "@@\n"
                " # Notes\n"
                " \n"
                "-old line\n"
                "+new line\n"
                " keep me\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert target.read_text(encoding="utf-8") == "# Notes\n\nnew line\nkeep me\n"
    assert observation.output["file_count"] == 1
    assert observation.output["changed_files"][0]["path"] == "notes.md"
    assert observation.output["changed_files"][0]["operation"] == "update"


def test_apply_patch_tool_deletes_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "obsolete.md"
    target.write_text("remove me\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {"patch": ("*** Begin Patch\n*** Delete File: obsolete.md\n*** End Patch\n")},
        action_id="step-1",
    )

    assert observation.status == "ok"
    assert not target.exists()
    assert observation.output["file_count"] == 1
    assert observation.output["changed_files"][0]["path"] == "obsolete.md"
    assert observation.output["changed_files"][0]["operation"] == "delete"


def test_apply_patch_tool_moves_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "drafts" / "pilot.md"
    source.parent.mkdir()
    source.write_text("# Pilot\n\nready\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: drafts/pilot.md\n"
                "*** Move to: docs/pilot.md\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    moved = tmp_path / "docs" / "pilot.md"
    assert observation.status == "ok"
    assert not source.exists()
    assert moved.read_text(encoding="utf-8") == "# Pilot\n\nready\n"
    assert observation.output["file_count"] == 1
    assert observation.output["changed_files"][0]["path"] == "docs/pilot.md"
    assert observation.output["changed_files"][0]["previous_path"] == "drafts/pilot.md"
    assert observation.output["changed_files"][0]["operation"] == "move"
    assert observation.output["changed_files"][0]["bytes"] == len(
        "# Pilot\n\nready\n".encode("utf-8")
    )


def test_apply_patch_tool_rejects_move_to_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "draft.md"
    target = tmp_path / "final.md"
    source.write_text("draft\n", encoding="utf-8")
    target.write_text("keep\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n*** Update File: draft.md\n*** Move to: final.md\n*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "file already exists: final.md" in observation.error
    assert source.read_text(encoding="utf-8") == "draft\n"
    assert target.read_text(encoding="utf-8") == "keep\n"


def test_apply_patch_tool_rejects_move_path_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "draft.md"
    source.write_text("draft\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: draft.md\n"
                "*** Move to: ../outside.md\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path must stay inside the workspace" in observation.error
    assert source.read_text(encoding="utf-8") == "draft\n"
    assert not (tmp_path.parent / "outside.md").exists()


def test_apply_patch_tool_rejects_update_when_context_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "notes.md"
    target.write_text("keep this\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: notes.md\n"
                "@@\n"
                "-missing line\n"
                "+replacement\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "update context not found" in observation.error
    assert target.read_text(encoding="utf-8") == "keep this\n"


def test_apply_patch_tool_rejects_delete_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "docs"
    target.mkdir()

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {"patch": ("*** Begin Patch\n*** Delete File: docs\n*** End Patch\n")},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path is a directory" in observation.error
    assert target.is_dir()


def test_apply_patch_tool_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {"patch": ("*** Begin Patch\n*** Add File: ../outside.md\n+nope\n*** End Patch\n")},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "path must stay inside the workspace" in observation.error
    assert not (tmp_path.parent / "outside.md").exists()


def test_apply_patch_tool_rejects_update_through_symlink(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "target.md"
    target.write_text("old line\n", encoding="utf-8")
    (tmp_path / "target-link.md").symlink_to(target)

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: target-link.md\n"
                "@@\n"
                "-old line\n"
                "+new line\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert observation.error == "path must not be a symlink"
    assert target.read_text(encoding="utf-8") == "old line\n"


def test_apply_patch_tool_rejects_overwriting_existing_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    existing = tmp_path / "README.md"
    existing.write_text("keep me\n", encoding="utf-8")

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {"patch": ("*** Begin Patch\n*** Add File: README.md\n+replace\n*** End Patch\n")},
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "invalid_tool_input"
    assert "file already exists" in observation.error
    assert existing.read_text(encoding="utf-8") == "keep me\n"


def test_apply_patch_tool_rolls_back_all_files_when_commit_fails(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    first.write_text("first old\n", encoding="utf-8")
    second.write_text("second old\n", encoding="utf-8")
    real_atomic_write = file_transaction._atomic_write_text
    write_count = 0

    def fail_second_write(target, content, *, mode=None):
        nonlocal write_count
        write_count += 1
        if write_count == 2:
            raise OSError("injected commit failure")
        real_atomic_write(target, content, mode=mode)

    monkeypatch.setattr(
        file_transaction,
        "_atomic_write_text",
        fail_second_write,
    )

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Update File: first.md\n"
                "@@\n"
                "-first old\n"
                "+first new\n"
                "*** Update File: second.md\n"
                "@@\n"
                "-second old\n"
                "+second new\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert observation.error_code == "tool_execution_failed"
    assert "injected commit failure" in observation.error
    assert first.read_text(encoding="utf-8") == "first old\n"
    assert second.read_text(encoding="utf-8") == "second old\n"


def test_apply_patch_tool_removes_created_directories_when_commit_fails(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    existing = tmp_path / "existing.md"
    existing.write_text("old\n", encoding="utf-8")
    real_atomic_write = file_transaction._atomic_write_text
    write_count = 0

    def fail_second_write(target, content, *, mode=None):
        nonlocal write_count
        write_count += 1
        if write_count == 2:
            raise OSError("injected commit failure")
        real_atomic_write(target, content, mode=mode)

    monkeypatch.setattr(
        file_transaction,
        "_atomic_write_text",
        fail_second_write,
    )

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Add File: generated/nested/new.md\n"
                "+new\n"
                "*** Update File: existing.md\n"
                "@@\n"
                "-old\n"
                "+updated\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert existing.read_text(encoding="utf-8") == "old\n"
    assert not (tmp_path / "generated").exists()


def test_apply_patch_tool_restores_deleted_file_when_later_commit_fails(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    deleted = tmp_path / "deleted.md"
    updated = tmp_path / "updated.md"
    deleted.write_text("restore me\n", encoding="utf-8")
    updated.write_text("old\n", encoding="utf-8")
    real_atomic_write = file_transaction._atomic_write_text

    def fail_commit_write(target, content, *, mode=None):
        if content == "updated\n":
            raise OSError("injected commit failure")
        real_atomic_write(target, content, mode=mode)

    monkeypatch.setattr(
        file_transaction,
        "_atomic_write_text",
        fail_commit_write,
    )

    observation = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n"
                "*** Delete File: deleted.md\n"
                "*** Update File: updated.md\n"
                "@@\n"
                "-old\n"
                "+updated\n"
                "*** End Patch\n"
            )
        },
        action_id="step-1",
    )

    assert observation.status == "failed"
    assert deleted.read_text(encoding="utf-8") == "restore me\n"
    assert updated.read_text(encoding="utf-8") == "old\n"


def test_apply_patch_records_checkpoint_and_revert_creates_redo_checkpoint(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KAGENT_PATCH_STATE_DIR", str(tmp_path / "patch-state"))
    target = tmp_path / "notes.md"
    target.write_text("before\n", encoding="utf-8")

    applied = execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n*** Update File: notes.md\n@@\n-before\n+after\n*** End Patch\n"
            )
        },
        action_id="step-1",
    )
    history = execute_runtime_tool(
        default_runtime_tools(),
        "patch_history",
        {},
        action_id="step-2",
    )
    checkpoint_id = history.output["checkpoints"][0]["checkpoint_id"]
    reverted = execute_runtime_tool(
        default_runtime_tools(),
        "revert_patch",
        {"checkpoint_id": checkpoint_id, "paths": ["notes.md"]},
        action_id="step-3",
    )

    assert applied.status == "ok"
    assert history.status == "ok"
    assert history.output["checkpoint_count"] == 1
    assert history.output["checkpoints"][0]["paths"] == ["notes.md"]
    assert reverted.status == "ok"
    assert reverted.output["reverted_checkpoint_id"] == checkpoint_id
    assert reverted.output["checkpoint_id"] != checkpoint_id
    assert target.read_text(encoding="utf-8") == "before\n"
    redo_history = execute_runtime_tool(
        default_runtime_tools(),
        "patch_history",
        {},
        action_id="step-4",
    )
    assert redo_history.output["checkpoint_count"] == 2


def test_revert_patch_rejects_workspace_changes_after_checkpoint(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KAGENT_PATCH_STATE_DIR", str(tmp_path / "patch-state"))
    target = tmp_path / "notes.md"
    target.write_text("before\n", encoding="utf-8")
    execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n*** Update File: notes.md\n@@\n-before\n+after\n*** End Patch\n"
            )
        },
        action_id="step-1",
    )
    history = execute_runtime_tool(
        default_runtime_tools(),
        "patch_history",
        {},
        action_id="step-2",
    )
    target.write_text("user edit\n", encoding="utf-8")

    reverted = execute_runtime_tool(
        default_runtime_tools(),
        "revert_patch",
        {
            "checkpoint_id": history.output["checkpoints"][0]["checkpoint_id"],
            "paths": ["notes.md"],
        },
        action_id="step-3",
    )

    assert reverted.status == "failed"
    assert reverted.error_code == "invalid_tool_input"
    assert "current SHA-256 does not match checkpoint" in reverted.error
    assert target.read_text(encoding="utf-8") == "user edit\n"


def test_revert_patch_rejects_workspace_symlink_without_touching_target(
    tmp_path,
    monkeypatch,
):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "notes.md"
    outside = tmp_path.parent / f"{tmp_path.name}-outside.md"
    target.write_text("before\n", encoding="utf-8")
    execute_runtime_tool(
        default_runtime_tools(),
        "apply_patch",
        {
            "patch": (
                "*** Begin Patch\n*** Update File: notes.md\n@@\n-before\n+after\n*** End Patch\n"
            )
        },
        action_id="step-1",
    )
    history = execute_runtime_tool(
        default_runtime_tools(),
        "patch_history",
        {},
        action_id="step-2",
    )
    target.unlink()
    outside.write_text("after\n", encoding="utf-8")
    target.symlink_to(outside)

    reverted = execute_runtime_tool(
        default_runtime_tools(),
        "revert_patch",
        {
            "checkpoint_id": history.output["checkpoints"][0]["checkpoint_id"],
            "paths": ["notes.md"],
        },
        action_id="step-3",
    )

    assert reverted.status == "failed"
    assert reverted.error == "path must not be a symlink"
    assert outside.read_text(encoding="utf-8") == "after\n"
