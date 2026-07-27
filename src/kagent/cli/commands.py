from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SessionCommand:
    primary: str
    description: str
    aliases: tuple[str, ...] = ()


_SESSION_COMMANDS: tuple[SessionCommand, ...] = (
    SessionCommand("/help", "command palette", ("/?",)),
    SessionCommand("/pwd", "show working directory", ("/cwd",)),
    SessionCommand("/cd PATH", "change working directory", ("/cd",)),
    SessionCommand("/status", "show shell state", ("/stat",)),
    SessionCommand("/memory", "review compact memory", ("/mem",)),
    SessionCommand(
        "/compact-memory",
        "compact remembered context now",
        ("/compress-memory",),
    ),
    SessionCommand("/clear", "clear remembered turns", ("/clear-memory",)),
    SessionCommand(
        "/reset",
        "clear memory and prompt history",
        ("/reset-session",),
    ),
    SessionCommand(
        "/config",
        "show redacted provider config",
        ("/provider",),
    ),
    SessionCommand("/tools", "show available actions", ("/actions",)),
)


def runtime_session_commands() -> tuple[SessionCommand, ...]:
    return _SESSION_COMMANDS


__all__ = ["SessionCommand", "runtime_session_commands"]
