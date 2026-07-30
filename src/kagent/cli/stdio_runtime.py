"""Adapt newline-delimited stdin/stdout to a :class:`StdioRuntimeSession`.

This module owns framing only: parse one request, preserve live control delivery,
and serialize one event per line. Session lifecycle and worker threads live in
``runtime_session``.
"""

from __future__ import annotations

import json
import sys
import warnings
from typing import Any, Dict, Iterable, TextIO

from kagent.cli.runtime_session import StdioRuntimeSession
from kagent.utils.json_output import json_ready

Request = Dict[str, Any]


def main() -> None:
    warnings.filterwarnings("ignore")
    run_stdio_runtime(sys.stdin, sys.stdout)


def run_stdio_runtime(stdin: TextIO, stdout: TextIO) -> None:
    try:
        session = StdioRuntimeSession(stdout)
    except (OSError, ValueError) as exc:
        _emit(stdout, {"type": "runtime_unavailable", "message": str(exc)})
        return
    _emit(stdout, session.ready_event())
    recovered_approval = session.recovered_approval_event()
    if recovered_approval is not None:
        _emit(stdout, recovered_approval)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = _parse_request(line)
        except ValueError as exc:
            session.fail("invalid_json", str(exc))
            continue
        if not _is_live_control_request(request):
            session.wait_until_idle()
        session.handle(request)
    session.wait_until_idle()


def _is_live_control_request(request: Request) -> bool:
    return request.get("type") in {"cancel_request", "steer_request"}


def _parse_request(line: str) -> Request:
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON request: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError("request must be a JSON object")
    return payload


def _emit(stdout: TextIO, payload: Dict[str, Any]) -> None:
    stdout.write(json.dumps(json_ready(payload), ensure_ascii=False, sort_keys=True) + "\n")
    stdout.flush()


__all__: Iterable[str] = ["StdioRuntimeSession", "run_stdio_runtime", "main"]


if __name__ == "__main__":
    main()
