from __future__ import annotations

import json
from typing import Any

from kagent.cli.memory import (
    RuntimeSessionMemory,
    compact_runtime_session_memory,
    redact_runtime_session_memory_text,
)
from kagent.utils.json_output import json_ready

RUNTIME_MEMORY_MAX_TURNS = 12
_MEMORY_MAX_CHARS = 4000
_MEMORY_RECENT_TURNS = 6
_MEMORY_SUMMARY_CHARS = 2400
_MEMORY_MAX_FACTS = 16
_MEMORY_MAX_OPEN_ITEMS = 16
_MEMORY_PROMPT_SUMMARY_CHARS = 1600
_MEMORY_PROMPT_MAX_FACTS = 4
_MEMORY_PROMPT_MAX_OPEN_ITEMS = 4
_MEMORY_PROMPT_LINE_CHARS = 180


def runtime_goal_with_memory(
    goal: str,
    session_memory: RuntimeSessionMemory,
) -> str:
    if not session_memory:
        return goal
    memory_lines = _runtime_compact_memory_lines(session_memory)
    recent_lines = []
    for turn in session_memory.turns[-RUNTIME_MEMORY_MAX_TURNS:]:
        user = _compact_runtime_memory_text(turn.get("user", ""))
        assistant = _compact_runtime_memory_text(turn.get("assistant", ""))
        if user:
            recent_lines.append(f"User: {user}")
        if assistant:
            recent_lines.append(f"Assistant: {assistant}")
    if recent_lines:
        memory_text = _bounded_runtime_memory_context(memory_lines, recent_lines)
    else:
        memory_text = "\n".join(memory_lines)
    return (
        "Compacted conversation memory from this interactive session:\n"
        f"{memory_text}\n\n"
        "Use the memory above to resolve references, user identity, prior "
        "requests, and follow-up questions. Answer the current user message; "
        "do not answer as if the user is asking about the model identity unless "
        "they explicitly ask who the assistant/model is.\n\n"
        "Current user message:\n"
        f"{goal}"
    )


def remember_runtime_turn(
    session_memory: RuntimeSessionMemory,
    goal: str,
    payload: Any,
) -> None:
    if not isinstance(payload, dict):
        return
    answer = str(payload.get("answer", "")).strip()
    if not answer:
        answer = _runtime_memory_answer_from_observations(payload.get("observations"))
    session_memory.append(
        {
            "user": _compact_runtime_memory_text(goal),
            "assistant": _compact_runtime_memory_text(answer),
        }
    )
    compact_runtime_conversation_memory(session_memory)


def compact_runtime_conversation_memory(
    session_memory: RuntimeSessionMemory,
) -> int:
    """Compact a runtime conversation using the same limits as automatic memory."""
    before_count = session_memory.compacted_turn_count
    compact_runtime_session_memory(
        session_memory,
        max_recent_turns=_MEMORY_RECENT_TURNS,
        max_summary_chars=_MEMORY_SUMMARY_CHARS,
        max_facts=_MEMORY_MAX_FACTS,
        max_open_items=_MEMORY_MAX_OPEN_ITEMS,
    )
    return session_memory.compacted_turn_count - before_count


def _runtime_compact_memory_lines(session_memory: RuntimeSessionMemory) -> list[str]:
    lines = []
    if session_memory.summary:
        lines.append("Summary:")
        summary = _bounded_runtime_memory_text(
            session_memory.summary,
            _MEMORY_PROMPT_SUMMARY_CHARS,
        )
        if summary:
            lines.append(f"  {summary}")
    if session_memory.facts:
        lines.append("Durable facts:")
        lines.extend(
            f"  - {_bounded_runtime_memory_text(fact, _MEMORY_PROMPT_LINE_CHARS)}"
            for fact in session_memory.facts[-_MEMORY_PROMPT_MAX_FACTS:]
        )
    if session_memory.open_items:
        lines.append("Open items:")
        lines.extend(
            f"  - {_bounded_runtime_memory_text(item, _MEMORY_PROMPT_LINE_CHARS)}"
            for item in session_memory.open_items[-_MEMORY_PROMPT_MAX_OPEN_ITEMS:]
        )
    return lines


def _bounded_runtime_memory_context(
    structured_lines: list[str],
    recent_lines: list[str],
) -> str:
    lines = [*structured_lines, "Recent turns:"]
    current_chars = len("\n".join(lines))
    selected_recent_lines = []
    for line in reversed(recent_lines):
        line_chars = len(line) + 1
        if current_chars + line_chars > _MEMORY_MAX_CHARS:
            break
        selected_recent_lines.append(line)
        current_chars += line_chars
    lines.extend(reversed(selected_recent_lines))
    return "\n".join(lines)


def _runtime_memory_answer_from_observations(observations: Any) -> str:
    if not isinstance(observations, list):
        return ""
    snippets = []
    for observation in observations[-3:]:
        if not isinstance(observation, dict):
            continue
        tool = str(observation.get("tool", "")).strip()
        status = str(observation.get("status", "")).strip()
        output_summary = _summarize_runtime_output(observation.get("output"))
        snippets.append(_join_non_empty([tool, status, output_summary], " "))
    return "; ".join(snippet for snippet in snippets if snippet)


def _summarize_runtime_output(output: Any) -> str:
    if not isinstance(output, dict) or not output:
        return ""
    preferred_keys = [
        "url",
        "path",
        "changed_files",
        "file_count",
        "application",
        "opened",
        "status_code",
        "content_type",
        "artifact_id",
        "title",
    ]
    items = [
        f"{key}={_short_runtime_value(output[key])}"
        for key in preferred_keys
        if key in output
    ]
    if not items:
        items = [
            f"{key}={_short_runtime_value(output[key])}"
            for key in sorted(output)[:3]
        ]
    return ", ".join(items)


def _short_runtime_value(value: Any) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, bool):
        text = json.dumps(value)
    elif isinstance(value, (int, float)):
        text = str(value)
    else:
        text = json.dumps(json_ready(value), ensure_ascii=False, sort_keys=True)
    return text if len(text) <= 96 else text[:93] + "..."


def _join_non_empty(values: list[str], separator: str) -> str:
    return separator.join(value for value in values if value)


def _compact_runtime_memory_text(text: str) -> str:
    return _bounded_runtime_memory_text(text, 500)


def _bounded_runtime_memory_text(text: str, max_chars: int) -> str:
    compact = " ".join(redact_runtime_session_memory_text(str(text)).split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 3] + "..."


__all__ = [
    "RUNTIME_MEMORY_MAX_TURNS",
    "compact_runtime_conversation_memory",
    "remember_runtime_turn",
    "runtime_goal_with_memory",
]
