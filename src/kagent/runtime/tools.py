"""Expose the public runtime-tool facade.

Runtime and CLI callers import only this module. Private domain groups own
schemas and handlers; this facade assembles one registry and rejects collisions.
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from kagent.runtime._tools import effects as _effects
from kagent.runtime._tools.contract import (
    RuntimeToolSpec,
    execute_runtime_tool,
)
from kagent.runtime._tools.effects import (
    _validate_http_request_url as _validate_http_request_url,
)
from kagent.runtime._tools.effects import build_effects_tools
from kagent.runtime._tools.effects import socket as socket
from kagent.runtime._tools.effects import subprocess as subprocess
from kagent.runtime._tools.effects import urllib as urllib
from kagent.runtime._tools.files import build_files_tools
from kagent.runtime._tools.skills import build_skills_tools
from kagent.runtime._tools.structured import build_structured_tools
from kagent.runtime._tools.workspace import build_workspace_tools
from kagent.runtime.policy import RuntimePolicy


def default_runtime_tools(
    *,
    runtime_workspace_dir: str = "",
    runtime_skills_dir: str = "",
    delegate_runner: Callable[[str, int], Dict[str, Any]] | None = None,
    include_delegate_tool: bool = True,
) -> Dict[str, RuntimeToolSpec]:
    # Preserve the former facade's injectable stdlib seams while callers migrate.
    _effects.socket = socket
    _effects.subprocess = subprocess
    _effects.urllib = urllib
    groups = (
        build_files_tools(runtime_workspace_dir),
        build_workspace_tools(runtime_workspace_dir),
        build_effects_tools(runtime_workspace_dir),
        build_structured_tools(),
        build_skills_tools(
            runtime_skills_dir,
            delegate_runner=delegate_runner,
            include_delegate_tool=include_delegate_tool,
        ),
    )
    registry: Dict[str, RuntimeToolSpec] = {}
    for group in groups:
        duplicates = registry.keys() & group.keys()
        if duplicates:
            names = ", ".join(sorted(duplicates))
            raise ValueError(f"duplicate runtime tool name(s): {names}")
        registry.update(group)
    return registry


def registered_runtime_tool_metadata() -> list[Dict[str, Any]]:
    return runtime_tool_metadata(default_runtime_tools())


def runtime_tool_metadata(
    tools: Dict[str, RuntimeToolSpec],
) -> list[Dict[str, Any]]:
    default_allowed_tools = RuntimePolicy().allowed_tools
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "approval_required_by_default": str(tool.name not in default_allowed_tools).lower(),
            "input_schema": tool.input_schema,
            "output_schema": tool.output_schema,
            "timeout_seconds": f"{tool.timeout_seconds:.1f}",
        }
        for tool in sorted(tools.values(), key=lambda item: item.name)
    ]


__all__ = [
    "RuntimeToolSpec",
    "default_runtime_tools",
    "execute_runtime_tool",
    "registered_runtime_tool_metadata",
    "runtime_tool_metadata",
]
