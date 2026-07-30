"""Build workspace file observation and checkpointed patch tools."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from kagent.runtime._tools.contract import RuntimeToolSpec
from kagent.runtime.file_transaction import capture_text_states, workspace_transaction
from kagent.runtime.patch_checkpoints import (
    PatchCheckpointStore,
    commit_checkpointed_text_changes,
)

_APPLY_PATCH_MAX_BYTES = 20000

_READ_FILE_MAX_BYTES = 65536

_LIST_FILES_MAX_DEPTH = 5

_LIST_FILES_MAX_ENTRIES = 500


@dataclass(frozen=True)
class _PatchOperation:
    operation: str
    relative_path: str
    destination_path: str = ""
    content: str = ""
    lines: tuple[str, ...] = ()


_APPLY_PATCH_CHANGED_FILE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["path", "operation", "bytes", "sha256"],
    "properties": {
        "path": {"type": "string"},
        "previous_path": {"type": "string"},
        "operation": {"type": "string", "enum": ["add", "update", "delete", "move"]},
        "bytes": {"type": "number", "minimum": 0},
        "sha256": {"type": "string"},
    },
    "additionalProperties": False,
}

_APPLY_PATCH_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["changed_files", "file_count"],
    "properties": {
        "changed_files": {
            "type": "array",
            "items": _APPLY_PATCH_CHANGED_FILE_OUTPUT_SCHEMA,
        },
        "file_count": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_PATCH_HISTORY_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["checkpoints", "checkpoint_count"],
    "properties": {
        "checkpoints": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["checkpoint_id", "created_at", "file_count", "paths"],
                "properties": {
                    "checkpoint_id": {"type": "string"},
                    "created_at": {"type": "string"},
                    "file_count": {"type": "number", "minimum": 0},
                    "paths": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
        },
        "checkpoint_count": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_REVERT_PATCH_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "checkpoint_id",
        "reverted_checkpoint_id",
        "changed_files",
        "file_count",
    ],
    "properties": {
        "checkpoint_id": {"type": "string"},
        "reverted_checkpoint_id": {"type": "string"},
        "changed_files": {
            "type": "array",
            "items": _APPLY_PATCH_CHANGED_FILE_OUTPUT_SCHEMA,
        },
        "file_count": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_READ_FILE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["path", "content", "bytes", "truncated", "sha256"],
    "properties": {
        "path": {"type": "string"},
        "content": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
        "sha256": {"type": "string"},
    },
    "additionalProperties": False,
}

_LIST_FILES_ENTRY_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["path", "type", "bytes"],
    "properties": {
        "path": {"type": "string"},
        "type": {"type": "string", "enum": ["directory", "file"]},
        "bytes": {"type": "number", "minimum": 0},
    },
    "additionalProperties": False,
}

_LIST_FILES_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["root", "entries", "file_count", "truncated"],
    "properties": {
        "root": {"type": "string"},
        "entries": {"type": "array", "items": _LIST_FILES_ENTRY_OUTPUT_SCHEMA},
        "file_count": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}


def _read_file(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    relative_path = input_payload.get("path")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    normalized_path = relative_path.strip()
    max_bytes = int(input_payload.get("max_bytes", _READ_FILE_MAX_BYTES))
    workspace_root = Path.cwd().resolve()
    target = _resolve_workspace_relative_path(workspace_root, normalized_path)
    if not target.exists():
        raise ValueError(f"file does not exist: {normalized_path}")
    if target.is_dir():
        raise ValueError(f"path is a directory: {normalized_path}")
    body = target.read_bytes()
    truncated = len(body) > max_bytes
    visible_body = body[:max_bytes] if truncated else body
    return {
        "path": _workspace_output_path(workspace_root, target),
        "content": visible_body.decode("utf-8", errors="replace"),
        "bytes": len(visible_body),
        "truncated": truncated,
        "sha256": hashlib.sha256(body).hexdigest(),
    }


def _list_files(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    relative_path = input_payload.get("path", ".")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    normalized_path = relative_path.strip()
    max_depth = int(input_payload.get("max_depth", _LIST_FILES_MAX_DEPTH))
    limit = int(input_payload.get("limit", _LIST_FILES_MAX_ENTRIES))
    workspace_root = Path.cwd().resolve()
    root = _resolve_workspace_relative_path(workspace_root, normalized_path)
    if not root.exists():
        raise ValueError(f"path does not exist: {normalized_path}")
    if root.is_file():
        entries = [_file_entry(workspace_root, root)]
        return {
            "root": _workspace_output_path(workspace_root, root),
            "entries": entries,
            "file_count": len(entries),
            "truncated": False,
        }
    entries = []
    truncated = False
    for path in _iter_workspace_entries(root, max_depth=max_depth):
        if len(entries) >= limit:
            truncated = True
            break
        entries.append(_file_entry(workspace_root, path))
    return {
        "root": _workspace_output_path(workspace_root, root),
        "entries": entries,
        "file_count": len(entries),
        "truncated": truncated,
    }


def _apply_patch(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    patch = input_payload.get("patch")
    if not isinstance(patch, str) or not patch.strip():
        raise ValueError("patch must be a non-empty string")
    operations = _parse_workspace_patch(patch)
    workspace_root = Path.cwd().resolve()
    store = PatchCheckpointStore.from_environment()
    store.recover_prepared(workspace_root)
    with workspace_transaction(workspace_root):
        return _stage_and_commit_workspace_patch(workspace_root, operations, store)


def _stage_and_commit_workspace_patch(
    workspace_root: Path,
    operations: list[_PatchOperation],
    store: PatchCheckpointStore,
) -> Dict[str, Any]:
    staged_contents: dict[Path, str | None] = {}
    changed_files = []

    for operation in operations:
        target = _resolve_workspace_relative_path(workspace_root, operation.relative_path)
        current_content = _staged_or_disk_content(target, staged_contents)
        if operation.operation == "add":
            if current_content is not None:
                raise ValueError(f"file already exists: {operation.relative_path}")
            next_content: str | None = operation.content
        elif operation.operation == "update":
            if current_content is None:
                raise ValueError(f"file does not exist: {operation.relative_path}")
            next_content = _apply_update_lines(
                current_content,
                operation.lines,
                operation.relative_path,
            )
        elif operation.operation == "delete":
            if current_content is None:
                raise ValueError(f"file does not exist: {operation.relative_path}")
            if target.is_dir():
                raise ValueError(f"path is a directory: {operation.relative_path}")
            next_content = None
        elif operation.operation == "move":
            if current_content is None:
                raise ValueError(f"file does not exist: {operation.relative_path}")
            if target.is_dir():
                raise ValueError(f"path is a directory: {operation.relative_path}")
            destination = _resolve_workspace_relative_path(
                workspace_root,
                operation.destination_path,
            )
            if destination == target:
                raise ValueError("move destination must differ from source")
            if _staged_or_disk_content(destination, staged_contents) is not None:
                raise ValueError(f"file already exists: {operation.destination_path}")
            next_content = current_content
            if operation.lines:
                next_content = _apply_update_lines(
                    current_content,
                    operation.lines,
                    operation.relative_path,
                )
            staged_contents[target] = None
            staged_contents[destination] = next_content
            encoded = next_content.encode("utf-8")
            changed_files.append(
                {
                    "path": operation.destination_path,
                    "previous_path": operation.relative_path,
                    "operation": operation.operation,
                    "bytes": len(encoded),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                }
            )
            continue
        else:  # pragma: no cover - parser owns the operation enum
            raise ValueError(f"unsupported patch operation: {operation.operation}")

        staged_contents[target] = next_content
        encoded = (next_content or "").encode("utf-8")
        changed_files.append(
            {
                "path": operation.relative_path,
                "operation": operation.operation,
                "bytes": len(encoded),
                "sha256": hashlib.sha256(encoded).hexdigest(),
            }
        )

    commit_checkpointed_text_changes(
        store,
        workspace_root,
        staged_contents,
    )
    return {"changed_files": changed_files, "file_count": len(changed_files)}


def _patch_history(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    limit = int(input_payload.get("limit", 20))
    workspace_root = Path.cwd().resolve()
    store = PatchCheckpointStore.from_environment()
    store.recover_prepared(workspace_root)
    return store.history(workspace_root, limit=limit)


def _revert_patch(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    checkpoint_id = input_payload.get("checkpoint_id")
    paths = input_payload.get("paths")
    if not isinstance(checkpoint_id, str) or not checkpoint_id.strip():
        raise ValueError("checkpoint_id must be a non-empty string")
    if not isinstance(paths, list) or not all(isinstance(path, str) and path for path in paths):
        raise ValueError("paths must be a non-empty string array")
    workspace_root = Path.cwd().resolve()
    store = PatchCheckpointStore.from_environment()
    store.recover_prepared(workspace_root)
    with workspace_transaction(workspace_root):
        revert = store.load_revert(workspace_root, checkpoint_id.strip())
        checkpoint_paths = [
            target.relative_to(workspace_root).as_posix() for target in revert.staged_contents
        ]
        if paths != checkpoint_paths:
            raise ValueError("paths do not match the reviewed checkpoint")
        for target in revert.staged_contents:
            _reject_symlink_path_parts(
                workspace_root,
                target.relative_to(workspace_root),
            )
        current_states = capture_text_states(revert.expected_current)
        for target, expected_content in revert.expected_current.items():
            if current_states[target].content != expected_content:
                relative_path = target.relative_to(workspace_root).as_posix()
                raise ValueError(f"current SHA-256 does not match checkpoint: {relative_path}")
        new_checkpoint_id = commit_checkpointed_text_changes(
            store,
            workspace_root,
            revert.staged_contents,
            target_modes=revert.target_modes,
        )
    changed_files = []
    for target, content in revert.staged_contents.items():
        previous_content = revert.expected_current[target]
        if previous_content is None:
            operation = "add"
        elif content is None:
            operation = "delete"
        else:
            operation = "update"
        encoded = (content or "").encode("utf-8")
        changed_files.append(
            {
                "path": target.relative_to(workspace_root).as_posix(),
                "operation": operation,
                "bytes": len(encoded),
                "sha256": hashlib.sha256(encoded).hexdigest(),
            }
        )
    return {
        "checkpoint_id": new_checkpoint_id,
        "reverted_checkpoint_id": checkpoint_id.strip(),
        "changed_files": changed_files,
        "file_count": len(changed_files),
    }


def _parse_workspace_patch(patch: str) -> list[_PatchOperation]:
    lines = patch.splitlines()
    if not lines or lines[0] != "*** Begin Patch":
        raise ValueError("patch must start with *** Begin Patch")
    if lines[-1] != "*** End Patch":
        raise ValueError("patch must end with *** End Patch")
    operations = []
    index = 1
    while index < len(lines) - 1:
        line = lines[index]
        if line.startswith("*** Add File: "):
            relative_path = line.removeprefix("*** Add File: ").strip()
            if not relative_path:
                raise ValueError("patch file path is required")
            index += 1
            content_lines = []
            while index < len(lines) - 1 and not lines[index].startswith("*** "):
                content_line = lines[index]
                content_lines.append(
                    content_line[1:] if content_line.startswith("+") else content_line
                )
                index += 1
            if not content_lines:
                raise ValueError("add file patch must contain at least one content line")
            operations.append(
                _PatchOperation(
                    operation="add",
                    relative_path=relative_path,
                    content="\n".join(content_lines) + "\n",
                )
            )
            continue
        if line.startswith("*** Update File: "):
            relative_path = line.removeprefix("*** Update File: ").strip()
            if not relative_path:
                raise ValueError("patch file path is required")
            index += 1
            destination_path = ""
            if index < len(lines) - 1 and lines[index].startswith("*** Move to: "):
                destination_path = lines[index].removeprefix("*** Move to: ").strip()
                if not destination_path:
                    raise ValueError("move destination path is required")
                index += 1
            update_lines = []
            while index < len(lines) - 1 and not lines[index].startswith("*** "):
                update_line = lines[index]
                if update_line == "@@":
                    index += 1
                    continue
                update_lines.append(update_line)
                index += 1
            if not update_lines and not destination_path:
                raise ValueError("update file patch must contain at least one change line")
            if destination_path:
                operations.append(
                    _PatchOperation(
                        operation="move",
                        relative_path=relative_path,
                        destination_path=destination_path,
                        lines=tuple(update_lines),
                    )
                )
                continue
            operations.append(
                _PatchOperation(
                    operation="update",
                    relative_path=relative_path,
                    lines=tuple(update_lines),
                )
            )
            continue
        if line.startswith("*** Delete File: "):
            relative_path = line.removeprefix("*** Delete File: ").strip()
            if not relative_path:
                raise ValueError("patch file path is required")
            index += 1
            operations.append(_PatchOperation(operation="delete", relative_path=relative_path))
            continue
        raise ValueError(
            "only Add File, Update File, Move to, and Delete File patch hunks are supported"
        )
    if not operations:
        raise ValueError("patch must contain at least one file hunk")
    return operations


def _staged_or_disk_content(
    target: Path,
    staged_contents: dict[Path, str | None],
) -> str | None:
    if target in staged_contents:
        return staged_contents[target]
    if not target.exists():
        return None
    if target.is_dir():
        raise ValueError("path is a directory")
    return target.read_text(encoding="utf-8")


def _apply_update_lines(
    content: str,
    update_lines: tuple[str, ...],
    relative_path: str,
) -> str:
    old_lines = []
    new_lines = []
    for line in update_lines:
        if line.startswith(" "):
            value = line[1:]
            old_lines.append(value)
            new_lines.append(value)
            continue
        if line.startswith("-"):
            old_lines.append(line[1:])
            continue
        if line.startswith("+"):
            new_lines.append(line[1:])
            continue
        raise ValueError("update lines must start with space, -, +, or @@")
    if old_lines == new_lines:
        raise ValueError("update file patch must change file content")
    content_lines = content.splitlines()
    start = _find_subsequence(content_lines, old_lines)
    if start is None:
        raise ValueError(f"update context not found: {relative_path}")
    next_lines = content_lines[:start] + new_lines + content_lines[start + len(old_lines) :]
    return "\n".join(next_lines) + "\n"


def _find_subsequence(lines: list[str], needle: list[str]) -> int | None:
    if not needle:
        return None
    last_start = len(lines) - len(needle)
    for index in range(last_start + 1):
        if lines[index : index + len(needle)] == needle:
            return index
    return None


def _iter_workspace_entries(root: Path, *, max_depth: int):
    root_depth = len(root.parts)
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        if path.is_symlink():
            continue
        depth = len(path.parts) - root_depth
        if depth > max_depth:
            continue
        yield path


def _file_entry(workspace_root: Path, path: Path) -> Dict[str, Any]:
    if path.is_dir():
        return {
            "path": _workspace_output_path(workspace_root, path),
            "type": "directory",
            "bytes": 0,
        }
    return {
        "path": _workspace_output_path(workspace_root, path),
        "type": "file",
        "bytes": path.stat().st_size,
    }


def _workspace_output_path(workspace_root: Path, path: Path) -> str:
    try:
        relative = path.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError("path must stay inside the workspace") from exc
    output = relative.as_posix()
    return "." if output == "" else output


def _resolve_workspace_relative_path(workspace_root: Path, relative_path: str) -> Path:
    candidate_path = Path(relative_path)
    if candidate_path.is_absolute():
        raise ValueError("path must stay inside the workspace")
    if any(part in {"", ".", ".."} for part in candidate_path.parts):
        raise ValueError("path must stay inside the workspace")
    _reject_symlink_path_parts(workspace_root, candidate_path)
    normalized_path = os.path.normpath(relative_path)
    target = (workspace_root / normalized_path).resolve()
    try:
        target.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError("path must stay inside the workspace") from exc
    return target


def _reject_symlink_path_parts(workspace_root: Path, candidate_path: Path) -> None:
    current = workspace_root
    for part in candidate_path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("path must not be a symlink")
        if not current.exists():
            return


def build_files_tools(runtime_workspace_dir: str = "") -> Dict[str, RuntimeToolSpec]:
    tools = {
        "apply_patch": RuntimeToolSpec(
            name="apply_patch",
            description=(
                "Apply a Codex-style workspace patch. Supports adding, updating, "
                "moving, and deleting files "
                "inside the current workspace and rejects absolute paths, parent "
                "traversal, unsafe deletes, and accidental overwrites. To create hello.md, "
                "use exactly: *** Begin Patch\n*** Add File: hello.md\n+content\n*** End Patch"
            ),
            handler=_apply_patch,
            input_schema={
                "type": "object",
                "required": ["patch"],
                "properties": {
                    "patch": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _APPLY_PATCH_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_APPLY_PATCH_OUTPUT_SCHEMA,
        ),
        "list_files": RuntimeToolSpec(
            name="list_files",
            description=(
                "List files and directories inside the current workspace with "
                "bounded depth and entry count."
            ),
            handler=_list_files,
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "maxLength": 2048},
                    "max_depth": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": _LIST_FILES_MAX_DEPTH,
                    },
                    "limit": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _LIST_FILES_MAX_ENTRIES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_LIST_FILES_OUTPUT_SCHEMA,
        ),
        "patch_history": RuntimeToolSpec(
            name="patch_history",
            description=(
                "List committed file-change checkpoints for the current workspace. "
                "Use this before revert_patch and pass back the exact checkpoint ID "
                "and paths selected by the user."
            ),
            handler=_patch_history,
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "number", "minimum": 1, "maximum": 100},
                },
                "additionalProperties": False,
            },
            output_schema=_PATCH_HISTORY_OUTPUT_SCHEMA,
        ),
        "read_file": RuntimeToolSpec(
            name="read_file",
            description=(
                "Read a UTF-8 text file inside the current workspace with a bounded byte limit."
            ),
            handler=_read_file,
            input_schema={
                "type": "object",
                "required": ["path"],
                "properties": {
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _READ_FILE_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_READ_FILE_OUTPUT_SCHEMA,
        ),
        "revert_patch": RuntimeToolSpec(
            name="revert_patch",
            description=(
                "Restore files from a reviewed patch checkpoint. The exact paths from "
                "patch_history are required and current file SHA-256 values must still "
                "match the checkpoint. The revert creates a new checkpoint for redo."
            ),
            handler=_revert_patch,
            input_schema={
                "type": "object",
                "required": ["checkpoint_id", "paths"],
                "properties": {
                    "checkpoint_id": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 120,
                    },
                    "paths": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 200,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_REVERT_PATCH_OUTPUT_SCHEMA,
        ),
    }
    return tools
