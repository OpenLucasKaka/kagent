"""Build versioned virtual workspace tools behind the public tools facade."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

from kagent.runtime._tools.contract import RuntimeToolSpec
from kagent.runtime._tools.files import (
    _LIST_FILES_MAX_DEPTH,
    _LIST_FILES_MAX_ENTRIES,
    _READ_FILE_MAX_BYTES,
)
from kagent.runtime._tools.structured import _LONG_TEXT_MAX_LENGTH
from kagent.runtime.workspace import VIRTUAL_WORKSPACE_KINDS, RuntimeWorkspace

_RUNTIME_WORKSPACE_DIR_ENV_VARS = ("KAGENT_RUNTIME_WORKSPACE_DIR",)

_WORKSPACE_ASSET_METADATA_SCHEMA = {
    "type": "object",
    "required": [
        "kind",
        "path",
        "bytes",
        "sha256",
        "created_at",
        "updated_at",
        "metadata",
    ],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "path": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "sha256": {"type": "string"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "metadata": {"type": "object"},
    },
    "additionalProperties": False,
}

_WORKSPACE_READ_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "kind",
        "path",
        "bytes",
        "sha256",
        "created_at",
        "updated_at",
        "metadata",
        "content",
        "truncated",
    ],
    "properties": {
        **_WORKSPACE_ASSET_METADATA_SCHEMA["properties"],
        "content": {"type": "string"},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_LIST_ENTRY_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["path", "type", "bytes", "sha256"],
    "properties": {
        "path": {"type": "string"},
        "type": {"type": "string", "enum": ["directory", "file"]},
        "bytes": {"type": "number", "minimum": 0},
        "sha256": {"type": "string"},
    },
    "additionalProperties": False,
}

_WORKSPACE_LIST_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["kind", "root", "entries", "file_count", "truncated"],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "root": {"type": "string"},
        "entries": {
            "type": "array",
            "items": _WORKSPACE_LIST_ENTRY_OUTPUT_SCHEMA,
        },
        "file_count": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_SEARCH_MATCH_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["path", "line_number", "line", "byte_offset", "sha256"],
    "properties": {
        "path": {"type": "string"},
        "line_number": {"type": "number", "minimum": 1},
        "line": {"type": "string"},
        "byte_offset": {"type": "number", "minimum": 0},
        "sha256": {"type": "string"},
    },
    "additionalProperties": False,
}

_WORKSPACE_SEARCH_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["kind", "root", "query", "matches", "match_count", "truncated"],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "root": {"type": "string"},
        "query": {"type": "string"},
        "matches": {
            "type": "array",
            "items": _WORKSPACE_SEARCH_MATCH_OUTPUT_SCHEMA,
        },
        "match_count": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_HISTORY_REVISION_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "revision_id",
        "bytes",
        "sha256",
        "created_at",
        "content",
        "content_truncated",
    ],
    "properties": {
        "revision_id": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "sha256": {"type": "string"},
        "created_at": {"type": "string"},
        "content": {"type": "string"},
        "content_truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_HISTORY_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["kind", "path", "revisions", "revision_count", "truncated"],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "path": {"type": "string"},
        "revisions": {
            "type": "array",
            "items": _WORKSPACE_HISTORY_REVISION_OUTPUT_SCHEMA,
        },
        "revision_count": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_DIFF_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "kind",
        "path",
        "revision_id",
        "from_sha256",
        "to_sha256",
        "diff",
        "bytes",
        "truncated",
    ],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "path": {"type": "string"},
        "revision_id": {"type": "string"},
        "from_sha256": {"type": "string"},
        "to_sha256": {"type": "string"},
        "diff": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_WORKSPACE_RESTORE_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "kind",
        "path",
        "restored_revision_id",
        "previous_sha256",
        "sha256",
        "bytes",
        "updated_at",
    ],
    "properties": {
        "kind": {"type": "string", "enum": list(VIRTUAL_WORKSPACE_KINDS)},
        "path": {"type": "string"},
        "restored_revision_id": {"type": "string"},
        "previous_sha256": {"type": "string"},
        "sha256": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "updated_at": {"type": "string"},
    },
    "additionalProperties": False,
}


def _workspace_write(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path")
    content = input_payload.get("content")
    metadata = input_payload.get("metadata", {})
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    return _runtime_workspace(runtime_workspace_dir).write_text(
        kind,
        relative_path.strip(),
        content,
        metadata=metadata,
    )


def _workspace_read(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    return _runtime_workspace(runtime_workspace_dir).read_text(
        kind,
        relative_path.strip(),
        max_bytes=int(input_payload.get("max_bytes", _READ_FILE_MAX_BYTES)),
    )


def _workspace_list(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path", ".")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    return _runtime_workspace(runtime_workspace_dir).list(
        kind,
        relative_path.strip(),
        max_depth=int(input_payload.get("max_depth", _LIST_FILES_MAX_DEPTH)),
        limit=int(input_payload.get("limit", _LIST_FILES_MAX_ENTRIES)),
    )


def _workspace_history(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    return _runtime_workspace(runtime_workspace_dir).history(
        kind,
        relative_path.strip(),
        limit=int(input_payload.get("limit", 20)),
        max_bytes=int(input_payload.get("max_bytes", _READ_FILE_MAX_BYTES)),
    )


def _workspace_diff(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path")
    revision_id = input_payload.get("revision_id", "")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    if not isinstance(revision_id, str):
        raise ValueError("revision_id must be a string")
    return _runtime_workspace(runtime_workspace_dir).diff(
        kind,
        relative_path.strip(),
        revision_id=revision_id.strip(),
        context_lines=int(input_payload.get("context_lines", 3)),
        max_bytes=int(input_payload.get("max_bytes", _READ_FILE_MAX_BYTES)),
    )


def _workspace_restore(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    relative_path = input_payload.get("path")
    revision_id = input_payload.get("revision_id")
    expected_current_sha256 = input_payload.get("expected_current_sha256")
    expected_revision_sha256 = input_payload.get("expected_revision_sha256")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    if not isinstance(revision_id, str) or not revision_id.strip():
        raise ValueError("revision_id must be a non-empty string")
    if not isinstance(expected_current_sha256, str):
        raise ValueError("expected_current_sha256 must be a string")
    if not isinstance(expected_revision_sha256, str):
        raise ValueError("expected_revision_sha256 must be a string")
    return _runtime_workspace(runtime_workspace_dir).restore(
        kind,
        relative_path.strip(),
        revision_id=revision_id.strip(),
        expected_current_sha256=expected_current_sha256.strip(),
        expected_revision_sha256=expected_revision_sha256.strip(),
    )


def _workspace_search(
    input_payload: Dict[str, Any],
    *,
    runtime_workspace_dir: str = "",
) -> Dict[str, Any]:
    kind = input_payload.get("kind")
    query = input_payload.get("query")
    relative_path = input_payload.get("path", ".")
    if not isinstance(kind, str):
        raise ValueError("kind must be a string")
    if not isinstance(query, str) or not query:
        raise ValueError("query must be a non-empty string")
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("path must be a non-empty string")
    return _runtime_workspace(runtime_workspace_dir).search(
        kind,
        query,
        relative_path.strip(),
        max_depth=int(input_payload.get("max_depth", _LIST_FILES_MAX_DEPTH)),
        limit=int(input_payload.get("limit", 50)),
        max_bytes=int(input_payload.get("max_bytes", _READ_FILE_MAX_BYTES)),
    )


def _runtime_workspace(runtime_workspace_dir: str = "") -> RuntimeWorkspace:
    if runtime_workspace_dir.strip():
        return RuntimeWorkspace(runtime_workspace_dir.strip())
    for env_var in _RUNTIME_WORKSPACE_DIR_ENV_VARS:
        configured = os.environ.get(env_var, "").strip()
        if configured:
            return RuntimeWorkspace(configured)
    return RuntimeWorkspace(Path.cwd() / ".kagent" / "runtime-workspace")


def build_workspace_tools(runtime_workspace_dir: str = "") -> Dict[str, RuntimeToolSpec]:
    tools = {
        "workspace_diff": RuntimeToolSpec(
            name="workspace_diff",
            description=(
                "Compare the current UTF-8 text asset in the runtime virtual "
                "workspace against a saved previous version and return a bounded "
                "unified diff."
            ),
            handler=lambda payload: _workspace_diff(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind", "path"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "revision_id": {"type": "string", "maxLength": 120},
                    "context_lines": {"type": "number", "minimum": 0, "maximum": 20},
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _READ_FILE_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_DIFF_OUTPUT_SCHEMA,
        ),
        "workspace_history": RuntimeToolSpec(
            name="workspace_history",
            description=(
                "Read previous versions saved before overwriting a UTF-8 text "
                "asset in the runtime virtual workspace."
            ),
            handler=lambda payload: _workspace_history(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind", "path"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "limit": {"type": "number", "minimum": 1, "maximum": 50},
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _READ_FILE_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_HISTORY_OUTPUT_SCHEMA,
        ),
        "workspace_list": RuntimeToolSpec(
            name="workspace_list",
            description=(
                "List assets inside a runtime virtual workspace directory with "
                "bounded depth and entry count."
            ),
            handler=lambda payload: _workspace_list(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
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
            output_schema=_WORKSPACE_LIST_OUTPUT_SCHEMA,
        ),
        "workspace_read": RuntimeToolSpec(
            name="workspace_read",
            description="Read a UTF-8 text asset from the runtime virtual workspace.",
            handler=lambda payload: _workspace_read(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind", "path"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _READ_FILE_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_READ_OUTPUT_SCHEMA,
        ),
        "workspace_restore": RuntimeToolSpec(
            name="workspace_restore",
            description=(
                "Restore a runtime virtual workspace text asset to a reviewed "
                "saved revision. Requires the expected current SHA-256 so a "
                "concurrent edit cannot be overwritten silently. The current "
                "content is saved as a new revision before restoration."
            ),
            handler=lambda payload: _workspace_restore(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": [
                    "kind",
                    "path",
                    "revision_id",
                    "expected_current_sha256",
                    "expected_revision_sha256",
                ],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "revision_id": {"type": "string", "minLength": 1, "maxLength": 120},
                    "expected_current_sha256": {
                        "type": "string",
                        "minLength": 64,
                        "maxLength": 64,
                    },
                    "expected_revision_sha256": {
                        "type": "string",
                        "minLength": 64,
                        "maxLength": 64,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_RESTORE_OUTPUT_SCHEMA,
        ),
        "workspace_search": RuntimeToolSpec(
            name="workspace_search",
            description=(
                "Search UTF-8 text assets inside a runtime virtual workspace "
                "directory with bounded depth, byte, and result limits."
            ),
            handler=lambda payload: _workspace_search(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind", "query"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "query": {"type": "string", "minLength": 1, "maxLength": 500},
                    "path": {"type": "string", "maxLength": 2048},
                    "max_depth": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": _LIST_FILES_MAX_DEPTH,
                    },
                    "limit": {"type": "number", "minimum": 1, "maximum": 50},
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _READ_FILE_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_SEARCH_OUTPUT_SCHEMA,
        ),
        "workspace_write": RuntimeToolSpec(
            name="workspace_write",
            description=(
                "Write UTF-8 text into the runtime virtual workspace. "
                "Kinds are workspace, reports, logs, policies, and memories. "
                "Paths are relative to the selected virtual directory and "
                "cannot escape it."
            ),
            handler=lambda payload: _workspace_write(
                payload,
                runtime_workspace_dir=runtime_workspace_dir,
            ),
            input_schema={
                "type": "object",
                "required": ["kind", "path", "content"],
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": list(VIRTUAL_WORKSPACE_KINDS),
                    },
                    "path": {"type": "string", "minLength": 1, "maxLength": 2048},
                    "content": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _LONG_TEXT_MAX_LENGTH,
                    },
                    "metadata": {"type": "object"},
                },
                "additionalProperties": False,
            },
            output_schema=_WORKSPACE_ASSET_METADATA_SCHEMA,
        ),
    }
    return tools
