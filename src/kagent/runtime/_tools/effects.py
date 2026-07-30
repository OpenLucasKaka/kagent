"""Build policy-gated shell, network, URL, and application effects."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict

from kagent.runtime._tools.contract import RuntimeToolSpec
from kagent.runtime._tools.files import (
    _resolve_workspace_relative_path,
    _workspace_output_path,
)
from kagent.runtime.sandbox import run_shell_sandboxed

_HTTP_REQUEST_MAX_BYTES = 65536

_HTTP_REQUEST_TIMEOUT_SECONDS = 10.0

_BLOCKED_HTTP_HOSTS = {"localhost", "localhost."}

_PROXY_SYNTHETIC_IPV4_NETWORK = ipaddress.ip_network("198.18.0.0/15")

_HTTP_REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}

_URL_SECRET_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "bearer",
    "password",
    "secret",
    "token",
)

_URL_SECRET_VALUE_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9:_-]{6,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._:/+=-]{6,}"),
)

_SHELL_COMMAND_MAX_LENGTH = 2000

_SHELL_COMMAND_MAX_OUTPUT_BYTES = 32768

_SHELL_COMMAND_DEFAULT_TIMEOUT_SECONDS = 10.0

_SHELL_COMMAND_MAX_TIMEOUT_SECONDS = 30.0

_SHELL_BACKGROUND_PATTERN = re.compile(r"(?<!&)&(?!&)")

_SHELL_INTERACTIVE_PATTERNS = (
    re.compile(r"\bpython[0-9.]*\s+-i\b"),
    re.compile(r"\b(ipython|node|ruby|irb)\b\s*$"),
    re.compile(r"\b(read|vim|vi|nano|less|more|top|tail\s+-f)\b"),
)

_SHELL_DESTRUCTIVE_PATTERNS = (
    re.compile(r"\brm\b(?=[^;&|]*-[A-Za-z]*r)(?=[^;&|]*-[A-Za-z]*f)"),
    re.compile(r"\bsudo\b"),
    re.compile(r"\b(?:chmod|chown|chgrp)\b(?=[^;&|]*\s-R\b)"),
    re.compile(r"\bdd\s+if="),
    re.compile(r"\b(?:mkfs|diskutil|shutdown|reboot|halt)\b"),
)

_SHELL_SECRET_EXPOSURE_PATTERNS = (
    re.compile(r"^\s*(?:env|printenv|set|export)\b(?:\s|$)"),
    re.compile(r"\b(?:cat|grep|awk|sed)\b[^;&|]*(?:^|[\s/\\])\.env(?:[\s.]|$)"),
    re.compile(r"\b(?:cat|grep|awk|sed)\b[^;&|]*(?:secret|token|api[_-]?key)", re.I),
)

_SHELL_NETWORK_COMMAND_PATTERNS = (
    re.compile(r"\b(?:curl|wget|ssh|scp|sftp|rsync|nc|netcat|telnet)\b"),
)

_SHELL_INLINE_NETWORK_CODE_PATTERNS = (
    re.compile(
        r"\bpython[0-9.]*\b[^;&|]*\s+-c\s+.+"
        r"\b(?:socket|urllib|http\.client|requests|httpx|aiohttp)\b",
        re.I,
    ),
    re.compile(
        r"\bnode\b[^;&|]*\s+-e\s+.+"
        r"(?:\bfetch\s*\(|require\s*\(\s*['\"](?:net|http|https|dgram)['\"]\s*\))",
        re.I,
    ),
)

_SHELL_PIPE_TO_SHELL_PATTERN = re.compile(r"\|\s*(?:sh|bash|zsh|python[0-9.]*|node|ruby)\b")

_APP_NAME_MAX_LENGTH = 120

_APP_NAME_ALLOWED_PATTERN = re.compile(r"^[\w .+()#&-]+$", re.UNICODE)

_APP_NAME_ALIASES = {
    "飞书": "Feishu",
    "feishu": "Feishu",
}

_OPEN_COMMAND_TIMEOUT_SECONDS = 10.0

_HTTP_REQUEST_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "url",
        "status_code",
        "content_type",
        "body_text",
        "bytes",
        "truncated",
    ],
    "properties": {
        "url": {"type": "string"},
        "status_code": {"type": "number", "minimum": 100, "maximum": 599},
        "content_type": {"type": "string"},
        "body_text": {"type": "string"},
        "bytes": {"type": "number", "minimum": 0},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}

_OPEN_URL_OUTPUT_SCHEMA = {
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

_OPEN_APP_OUTPUT_SCHEMA = {
    "type": "object",
    "required": ["application", "opened", "command"],
    "properties": {
        "application": {"type": "string"},
        "opened": {"type": "boolean"},
        "command": {"type": "string"},
    },
    "additionalProperties": False,
}

_SHELL_COMMAND_OUTPUT_SCHEMA = {
    "type": "object",
    "required": [
        "command",
        "cwd",
        "sandbox",
        "exit_code",
        "stdout",
        "stderr",
        "duration_seconds",
        "timed_out",
        "truncated",
    ],
    "properties": {
        "command": {"type": "string"},
        "cwd": {"type": "string"},
        "sandbox": {
            "type": "object",
            "required": [
                "enabled",
                "backend",
                "enforced",
                "filesystem",
                "network",
                "env_policy",
            ],
            "properties": {
                "enabled": {"type": "string", "enum": ["true"]},
                "backend": {
                    "type": "string",
                    "enum": ["linux-bwrap", "macos-seatbelt", "soft", "windows-soft"],
                },
                "enforced": {"type": "string", "enum": ["true", "false"]},
                "filesystem": {"type": "string", "enum": ["workspace"]},
                "network": {"type": "string", "enum": ["disabled"]},
                "env_policy": {"type": "string", "enum": ["minimal"]},
                "fallback_reason": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "exit_code": {"type": "number"},
        "stdout": {"type": "string"},
        "stderr": {"type": "string"},
        "duration_seconds": {"type": "number", "minimum": 0},
        "timed_out": {"type": "boolean"},
        "truncated": {"type": "boolean"},
    },
    "additionalProperties": False,
}


def _shell_command(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    command = input_payload.get("command")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must be a non-empty string")
    normalized_command = command.strip()
    _validate_shell_command(normalized_command)

    timeout_seconds = float(
        input_payload.get("timeout_seconds", _SHELL_COMMAND_DEFAULT_TIMEOUT_SECONDS)
    )
    max_output_bytes = int(input_payload.get("max_output_bytes", _SHELL_COMMAND_MAX_OUTPUT_BYTES))
    workspace_root = Path.cwd().resolve()
    cwd = _resolve_shell_cwd(workspace_root, input_payload.get("cwd", "."))
    sandbox_env = _shell_sandbox_env(workspace_root, cwd)
    sandbox = _shell_sandbox_metadata()
    started = time.perf_counter()
    timed_out = False
    try:
        sandbox_result = run_shell_sandboxed(
            normalized_command,
            workspace_root=workspace_root,
            cwd=cwd,
            env=sandbox_env,
            timeout_seconds=timeout_seconds,
        )
        sandbox = sandbox_result.metadata
        completed = sandbox_result.completed
        exit_code = completed.returncode
        stdout = completed.stdout or b""
        stderr = completed.stderr or b""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -1
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""
    duration_seconds = time.perf_counter() - started
    stdout, stderr, truncated = _truncate_shell_output(
        stdout,
        stderr,
        max_output_bytes=max_output_bytes,
    )
    return {
        "command": normalized_command,
        "cwd": _workspace_output_path(workspace_root, cwd),
        "sandbox": sandbox,
        "exit_code": exit_code,
        "stdout": stdout.decode("utf-8", errors="replace"),
        "stderr": stderr.decode("utf-8", errors="replace"),
        "duration_seconds": float(f"{duration_seconds:.4f}"),
        "timed_out": timed_out,
        "truncated": truncated,
    }


def _validate_shell_command(command: str) -> None:
    if "\x00" in command or "\n" in command or "\r" in command:
        raise ValueError("command must be a single line")
    if _SHELL_BACKGROUND_PATTERN.search(command):
        raise ValueError("background shell commands are not supported")
    for pattern in _SHELL_INTERACTIVE_PATTERNS:
        if pattern.search(command):
            raise ValueError("interactive shell commands are not supported")
    for pattern in _SHELL_DESTRUCTIVE_PATTERNS:
        if pattern.search(command):
            raise ValueError("high-risk shell commands are not supported")
    for pattern in _SHELL_SECRET_EXPOSURE_PATTERNS:
        if pattern.search(command):
            raise ValueError("secret-exposing shell commands are not supported")
    if _SHELL_PIPE_TO_SHELL_PATTERN.search(command):
        raise ValueError("pipe-to-shell commands are not supported")
    for pattern in _SHELL_NETWORK_COMMAND_PATTERNS:
        if pattern.search(command):
            raise ValueError("network shell commands are not supported; use http_request")
    for pattern in _SHELL_INLINE_NETWORK_CODE_PATTERNS:
        if pattern.search(command):
            raise ValueError("network shell commands are not supported; use http_request")


def _shell_sandbox_metadata() -> Dict[str, str]:
    return {
        "enabled": "true",
        "backend": "soft",
        "enforced": "false",
        "filesystem": "workspace",
        "network": "disabled",
        "env_policy": "minimal",
    }


def _shell_sandbox_env(workspace_root: Path, cwd: Path) -> Dict[str, str]:
    return {
        "HOME": str(workspace_root),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PATH": os.environ.get("PATH", os.defpath),
        "PWD": str(cwd),
        "KAGENT_RUNTIME_SANDBOX": "1",
        "KAGENT_SANDBOX_FILESYSTEM": "workspace",
        "KAGENT_SANDBOX_NETWORK": "disabled",
    }


def _resolve_shell_cwd(workspace_root: Path, relative_path: Any) -> Path:
    if relative_path in {"", "."}:
        return workspace_root
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("cwd must be a string")
    cwd = _resolve_workspace_relative_path(workspace_root, relative_path.strip())
    if not cwd.exists():
        raise ValueError(f"cwd does not exist: {relative_path}")
    if not cwd.is_dir():
        raise ValueError(f"cwd is not a directory: {relative_path}")
    return cwd


def _truncate_shell_output(
    stdout: bytes,
    stderr: bytes,
    *,
    max_output_bytes: int,
) -> tuple[bytes, bytes, bool]:
    remaining = max_output_bytes
    truncated = False
    if len(stdout) > remaining:
        stdout = stdout[:remaining]
        remaining = 0
        truncated = True
    else:
        remaining -= len(stdout)
    if len(stderr) > remaining:
        stderr = stderr[:remaining]
        truncated = True
    return stdout, stderr, truncated


def _http_request(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    url = input_payload.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty string")
    normalized_url = url.strip()
    _validate_http_request_url(normalized_url)
    max_bytes = int(input_payload.get("max_bytes", _HTTP_REQUEST_MAX_BYTES))
    request = urllib.request.Request(
        normalized_url,
        headers={"User-Agent": "kagent/0.1"},
        method="GET",
    )
    try:
        with _open_http_request_without_redirects(
            request,
            timeout_seconds=_HTTP_REQUEST_TIMEOUT_SECONDS,
        ) as response:
            body = response.read(max_bytes + 1)
            content_type = response.headers.get("Content-Type", "")
            status_code = int(response.status)
    except urllib.error.HTTPError as exc:
        body = exc.read(max_bytes + 1)
        content_type = exc.headers.get("Content-Type", "")
        status_code = int(exc.code)
    except urllib.error.URLError as exc:
        raise ValueError("http request failed") from exc
    truncated = len(body) > max_bytes
    if truncated:
        body = body[:max_bytes]
    return {
        "url": normalized_url,
        "status_code": status_code,
        "content_type": content_type,
        "body_text": body.decode("utf-8", errors="replace"),
        "bytes": len(body),
        "truncated": truncated,
    }


def _open_url(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    url = input_payload.get("url")
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty string")
    normalized_url = url.strip()
    _validate_open_url(normalized_url)
    attempts = [
        (
            ["osascript", "-e", _chrome_open_location_script(normalized_url)],
            "Google Chrome",
            "osascript Google Chrome",
        ),
        (["open", "-a", "Google Chrome", normalized_url], "Google Chrome", "open -a Google Chrome"),
        (["open", normalized_url], "default", "open"),
    ]
    last_error: BaseException | None = None
    for command_args, application, command_label in attempts:
        try:
            subprocess.run(
                command_args,
                check=True,
                capture_output=True,
                text=True,
                timeout=_OPEN_COMMAND_TIMEOUT_SECONDS,
            )
            return {
                "url": normalized_url,
                "opened": True,
                "application": application,
                "command": command_label,
            }
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("open url command timed out") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            last_error = exc
            continue
    raise ValueError("open url failed") from last_error


def _open_app(input_payload: Dict[str, Any]) -> Dict[str, Any]:
    application = input_payload.get("application")
    if not isinstance(application, str) or not application.strip():
        raise ValueError("application must be a non-empty string")
    normalized_application = " ".join(application.strip().split())
    normalized_application = _APP_NAME_ALIASES.get(
        normalized_application.casefold(),
        normalized_application,
    )
    _validate_open_app_name(normalized_application)
    attempts = [
        (
            ["osascript", "-e", _app_frontmost_script(normalized_application)],
            "osascript frontmost",
        ),
        (["open", "-a", normalized_application], "open -a"),
    ]
    last_error: BaseException | None = None
    for command_args, command_label in attempts:
        try:
            subprocess.run(
                command_args,
                check=True,
                capture_output=True,
                text=True,
                timeout=_OPEN_COMMAND_TIMEOUT_SECONDS,
            )
            return {
                "application": normalized_application,
                "opened": True,
                "command": command_label,
            }
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("open app command timed out") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            last_error = exc
            continue
    raise ValueError(
        f"application is not installed or cannot be opened: {normalized_application}"
    ) from last_error


def _app_frontmost_script(application: str) -> str:
    escaped = application.replace("\\", "\\\\").replace('"', '\\"')
    return (
        'tell application "System Events" to set frontmost of '
        f'first application process whose name is "{escaped}" to true'
    )


def _validate_open_app_name(application: str) -> None:
    if len(application) > _APP_NAME_MAX_LENGTH:
        raise ValueError("application name is too long")
    if "\x00" in application or "\n" in application or "\r" in application:
        raise ValueError("application must be a single line")
    if application.startswith("-"):
        raise ValueError("application must not start with -")
    if "/" in application or "\\" in application:
        raise ValueError("application must be an app name, not a path")
    if not _APP_NAME_ALLOWED_PATTERN.match(application):
        raise ValueError("application contains unsupported characters")


def _validate_open_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("url must start with http:// or https://")
    if not parsed.hostname:
        raise ValueError("url host is required")
    if parsed.username or parsed.password:
        raise ValueError("url must not contain credentials")
    _validate_url_without_secret_like_query_or_fragment(parsed)


def _chrome_open_location_script(url: str) -> str:
    escaped_url = _apple_script_string(url)
    return (
        'tell application "Google Chrome"\n'
        "  activate\n"
        "  if (count of windows) = 0 then make new window\n"
        "  tell front window\n"
        f"    make new tab at end of tabs with properties {{URL:{escaped_url}}}\n"
        "    set active tab index to (count of tabs)\n"
        "  end tell\n"
        "end tell"
    )


def _apple_script_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_http_request_without_redirects(
    request: urllib.request.Request,
    *,
    timeout_seconds: float,
):
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        return opener.open(request, timeout=timeout_seconds)
    except urllib.error.HTTPError as exc:
        if exc.code in _HTTP_REDIRECT_STATUS_CODES:
            return exc
        raise


def _validate_http_request_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("url must start with http:// or https://")
    if not parsed.hostname:
        raise ValueError("url host is required")
    if parsed.username or parsed.password:
        raise ValueError("url must not contain credentials")
    _validate_url_without_secret_like_query_or_fragment(parsed)
    host = parsed.hostname.strip().lower()
    if host in _BLOCKED_HTTP_HOSTS or host.endswith(".localhost"):
        raise ValueError("url host is not allowed")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        _validate_resolved_http_host(host, parsed.port)
        return
    if _is_blocked_http_address(address):
        raise ValueError("url host is not allowed")


def _validate_resolved_http_host(host: str, port: int | None) -> None:
    try:
        records = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("url host could not be resolved") from exc
    for record in records:
        sockaddr = record[4]
        if not sockaddr:
            continue
        try:
            address = ipaddress.ip_address(sockaddr[0])
        except ValueError as exc:
            raise ValueError("url host resolved to an invalid address") from exc
        if address in _PROXY_SYNTHETIC_IPV4_NETWORK:
            continue
        if _is_blocked_http_address(address):
            raise ValueError("url host is not allowed")


def _validate_url_without_secret_like_query_or_fragment(
    parsed: urllib.parse.ParseResult,
) -> None:
    for item in (parsed.query, parsed.fragment):
        if _has_secret_like_url_part(item):
            raise ValueError("url must not contain secret-like query or fragment")


def _has_secret_like_url_part(value: str) -> bool:
    if not value:
        return False
    pairs = urllib.parse.parse_qsl(value, keep_blank_values=True)
    if not pairs:
        pairs = [(value, "")]
    for key, item in pairs:
        normalized_key = key.lower().replace("-", "_")
        if any(part in normalized_key for part in _URL_SECRET_KEY_PARTS):
            return True
        if any(pattern.search(item) for pattern in _URL_SECRET_VALUE_PATTERNS):
            return True
    return False


def _is_blocked_http_address(address: ipaddress._BaseAddress) -> bool:
    return (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def build_effects_tools(runtime_workspace_dir: str = "") -> Dict[str, RuntimeToolSpec]:
    tools = {
        "http_request": RuntimeToolSpec(
            name="http_request",
            description=(
                "Fetch a URL with an HTTP GET request. This does not open a "
                "browser window; use open_url when the user asks to open a "
                "web page. This tool is policy-gated and should only run after "
                "explicit approval. Private, loopback, and link-local targets "
                "are rejected."
            ),
            handler=_http_request,
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 2048,
                    },
                    "max_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _HTTP_REQUEST_MAX_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_HTTP_REQUEST_OUTPUT_SCHEMA,
        ),
        "open_app": RuntimeToolSpec(
            name="open_app",
            description=(
                "Open a local macOS application by application name. Use this "
                "when the user asks to open an installed app such as Chrome, "
                "Cursor, WeChat, Feishu, or Terminal. The input is an app name, "
                "not a path or shell command."
            ),
            handler=_open_app,
            input_schema={
                "type": "object",
                "required": ["application"],
                "properties": {
                    "application": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _APP_NAME_MAX_LENGTH,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_OPEN_APP_OUTPUT_SCHEMA,
        ),
        "open_url": RuntimeToolSpec(
            name="open_url",
            description=(
                "Open an http:// or https:// URL in a local browser window on "
                "macOS. Uses Google Chrome automation first, with macOS open "
                "fallbacks. Use this when the user asks to open a web page."
            ),
            handler=_open_url,
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 2048,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_OPEN_URL_OUTPUT_SCHEMA,
        ),
        "shell_command": RuntimeToolSpec(
            name="shell_command",
            description=(
                "Run a bounded non-interactive shell command inside the current "
                "workspace. Captures stdout/stderr, returns the process exit code, "
                "rejects workspace escapes and obvious interactive/background "
                "commands, and is policy-gated by default."
            ),
            handler=_shell_command,
            input_schema={
                "type": "object",
                "required": ["command"],
                "properties": {
                    "command": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": _SHELL_COMMAND_MAX_LENGTH,
                    },
                    "cwd": {"type": "string", "maxLength": 2048},
                    "timeout_seconds": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _SHELL_COMMAND_MAX_TIMEOUT_SECONDS,
                    },
                    "max_output_bytes": {
                        "type": "number",
                        "minimum": 1,
                        "maximum": _SHELL_COMMAND_MAX_OUTPUT_BYTES,
                    },
                },
                "additionalProperties": False,
            },
            output_schema=_SHELL_COMMAND_OUTPUT_SCHEMA,
            timeout_seconds=_SHELL_COMMAND_MAX_TIMEOUT_SECONDS + 1,
        ),
    }
    return tools
