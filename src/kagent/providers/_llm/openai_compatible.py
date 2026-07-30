"""Implement OpenAI-compatible HTTP transport, streaming, retry, and errors."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterator

from kagent.providers._llm.config import (
    LLMProviderConfig,
    normalize_provider_kind,
)
from kagent.runtime.redaction import REDACTED_VALUE, redact_runtime_text


class OpenAICompatibleProvider:
    def __init__(
        self,
        config: LLMProviderConfig,
        *,
        urlopen: Callable[..., Any] = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not config.base_url:
            raise ValueError("base_url is required")
        if not config.model:
            raise ValueError("model is required")
        self.config = config
        self._urlopen = urlopen
        self._sleep = sleep
        self._last_request_diagnostics: Dict[str, str] = {}

    def complete(self, system: str, user: str) -> str:
        request = self._chat_completion_request(system, user, stream=False)
        body = self._request_json_with_retries(request)
        try:
            return str(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            self._mark_request_diagnostics_failed("response_error")
            raise RuntimeError("llm provider response missing message content") from exc

    def stream_complete(self, system: str, user: str) -> Iterator[str]:
        request = self._chat_completion_request(system, user, stream=True)
        yield from self._request_stream_with_retries(request)

    def request_diagnostics(self) -> Dict[str, str]:
        return dict(self._last_request_diagnostics)

    def _chat_completion_request(
        self,
        system: str,
        user: str,
        *,
        stream: bool,
    ) -> urllib.request.Request:
        endpoint = self.config.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
        }
        if stream:
            payload["stream"] = True
        headers = {
            "Content-Type": "application/json",
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

    def _request_json_with_retries(self, request: urllib.request.Request) -> Dict[str, Any]:
        max_attempts = self.config.max_retries + 1
        started = time.perf_counter()
        retry_count = 0
        for attempt in range(max_attempts):
            try:
                with self._urlopen(
                    request,
                    timeout=self.config.timeout_seconds,
                ) as response:
                    body = json.loads(response.read().decode("utf-8"))
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=False,
                        status="ok",
                    )
                    return body
            except urllib.error.HTTPError as exc:
                body = _read_http_error_body(exc)
                if attempt >= max_attempts - 1 or not _is_retryable_provider_error(
                    exc,
                    body,
                ):
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=False,
                        status="failed",
                        error_type=_provider_error_type(exc),
                        http_status=str(exc.code),
                        retryable_reason=_provider_retryable_reason(exc, body),
                    )
                    raise RuntimeError(
                        _provider_failure_message(exc, self.config.api_key, body)
                    ) from exc
                retry_count += 1
                retry_delay = _provider_retry_delay_seconds(exc, self.config)
                if retry_delay:
                    self._sleep(retry_delay)
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt >= max_attempts - 1 or not _is_retryable_provider_error(exc):
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=False,
                        status="failed",
                        error_type=_provider_error_type(exc),
                    )
                    raise RuntimeError(_provider_failure_message(exc, self.config.api_key)) from exc
                retry_count += 1
                if self.config.retry_backoff_seconds:
                    self._sleep(self.config.retry_backoff_seconds)
        self._set_request_diagnostics(
            started_at=started,
            attempt_count=max_attempts,
            retry_count=retry_count,
            stream=False,
            status="failed",
            error_type="exhausted",
        )
        raise RuntimeError("llm provider request failed")

    def _request_stream_with_retries(
        self,
        request: urllib.request.Request,
    ) -> Iterator[str]:
        max_attempts = self.config.max_retries + 1
        started = time.perf_counter()
        retry_count = 0
        for attempt in range(max_attempts):
            try:
                with self._urlopen(
                    request,
                    timeout=self.config.timeout_seconds,
                ) as response:
                    try:
                        yield from _stream_openai_chat_completion_chunks(response)
                    except RuntimeError:
                        self._set_request_diagnostics(
                            started_at=started,
                            attempt_count=attempt + 1,
                            retry_count=retry_count,
                            stream=True,
                            status="failed",
                            error_type="response_error",
                        )
                        raise
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=True,
                        status="ok",
                    )
                    return
            except urllib.error.HTTPError as exc:
                body = _read_http_error_body(exc)
                if attempt >= max_attempts - 1 or not _is_retryable_provider_error(
                    exc,
                    body,
                ):
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=True,
                        status="failed",
                        error_type=_provider_error_type(exc),
                        http_status=str(exc.code),
                        retryable_reason=_provider_retryable_reason(exc, body),
                    )
                    raise RuntimeError(
                        _provider_failure_message(exc, self.config.api_key, body)
                    ) from exc
                retry_count += 1
                retry_delay = _provider_retry_delay_seconds(exc, self.config)
                if retry_delay:
                    self._sleep(retry_delay)
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt >= max_attempts - 1 or not _is_retryable_provider_error(exc):
                    self._set_request_diagnostics(
                        started_at=started,
                        attempt_count=attempt + 1,
                        retry_count=retry_count,
                        stream=True,
                        status="failed",
                        error_type=_provider_error_type(exc),
                    )
                    raise RuntimeError(_provider_failure_message(exc, self.config.api_key)) from exc
                retry_count += 1
                if self.config.retry_backoff_seconds:
                    self._sleep(self.config.retry_backoff_seconds)
        self._set_request_diagnostics(
            started_at=started,
            attempt_count=max_attempts,
            retry_count=retry_count,
            stream=True,
            status="failed",
            error_type="exhausted",
        )
        raise RuntimeError("llm provider request failed")

    def _set_request_diagnostics(
        self,
        *,
        started_at: float,
        attempt_count: int,
        retry_count: int,
        stream: bool,
        status: str,
        error_type: str = "",
        http_status: str = "",
        retryable_reason: str = "",
    ) -> None:
        diagnostics = {
            "attempt_count": str(max(0, attempt_count)),
            "retry_count": str(max(0, retry_count)),
            "status": status,
            "stream": str(stream).lower(),
            "duration_seconds": f"{time.perf_counter() - started_at:.4f}",
        }
        if error_type:
            diagnostics["error_type"] = error_type
        if http_status:
            diagnostics["http_status"] = http_status
        if retryable_reason:
            diagnostics["retryable_reason"] = retryable_reason
        self._last_request_diagnostics = diagnostics

    def _mark_request_diagnostics_failed(self, error_type: str) -> None:
        diagnostics = dict(self._last_request_diagnostics)
        if not diagnostics:
            return
        diagnostics["status"] = "failed"
        diagnostics["error_type"] = error_type
        self._last_request_diagnostics = diagnostics


def build_llm_provider(
    config: LLMProviderConfig,
    *,
    urlopen: Callable[..., Any] = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
) -> OpenAICompatibleProvider:
    # DeepSeek, Qwen, Ollama, and many company gateways expose the same
    # /v1/chat/completions contract. Native protocol adapters can branch here.
    normalize_provider_kind(config.provider)
    return OpenAICompatibleProvider(config, urlopen=urlopen, sleep=sleep)


def _stream_openai_chat_completion_chunks(response: Any) -> Iterator[str]:
    while True:
        raw_line = response.readline()
        if raw_line == b"" or raw_line == "":
            return
        line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else str(raw_line)
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            return
        try:
            payload = json.loads(data)
            content = payload["choices"][0]["delta"].get("content", "")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise RuntimeError("llm provider stream chunk missing delta content") from exc
        if content:
            yield str(content)


def _is_retryable_provider_error(exc: BaseException, body: str = "") -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return (
            exc.code == 429
            or 500 <= exc.code <= 599
            or _provider_retryable_reason(exc, body) == "model_unloaded"
        )
    return isinstance(exc, (urllib.error.URLError, TimeoutError))


def _provider_retryable_reason(exc: BaseException, body: str = "") -> str:
    if (
        isinstance(exc, urllib.error.HTTPError)
        and exc.code == 400
        and "model unloaded" in body.lower()
    ):
        return "model_unloaded"
    return ""


def _provider_retry_delay_seconds(
    exc: BaseException,
    config: LLMProviderConfig,
) -> float:
    if isinstance(exc, urllib.error.HTTPError):
        retry_after = _numeric_retry_after_seconds(exc)
        if retry_after is not None:
            return retry_after
    return config.retry_backoff_seconds


def _provider_error_type(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return "http_error"
    if isinstance(exc, urllib.error.URLError):
        return "url_error"
    if isinstance(exc, TimeoutError):
        return "timeout"
    return "provider_error"


def _numeric_retry_after_seconds(exc: urllib.error.HTTPError) -> float | None:
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    if retry_after is None:
        return None
    try:
        seconds = float(str(retry_after).strip())
    except ValueError:
        return None
    if seconds < 0:
        return None
    return seconds


def _provider_failure_message(
    exc: BaseException,
    api_key: str,
    body: str = "",
) -> str:
    message = "llm provider request failed"
    if isinstance(exc, urllib.error.HTTPError):
        redacted_body = _redact_provider_text(body, api_key)
        if redacted_body:
            return f"{message}: http_status={exc.code} body={redacted_body}"
        return f"{message}: http_status={exc.code} reason={exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        reason = _redact_provider_text(str(exc.reason), api_key)
        if reason:
            return f"{message}: reason={reason}"
    if isinstance(exc, TimeoutError):
        return f"{message}: reason=timeout"
    return message


def _read_http_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read()
    except OSError:
        return ""
    if not body:
        return ""
    return body.decode("utf-8", errors="replace")[:500]


def _redact_provider_text(text: str, api_key: str) -> str:
    redacted = text
    if api_key:
        redacted = redacted.replace(api_key, REDACTED_VALUE)
    return redact_runtime_text(redacted)
