"""Expose the public LLM provider facade.

Configuration and HTTP transport are private implementation modules. Runtime and
CLI code import provider names only from this facade.
"""

from __future__ import annotations

from typing import Dict, Iterator, List, Optional

from kagent.providers._llm.config import (
    PROVIDER_CONFIG_SCHEMA_VERSION,
    LLMProviderConfig,
    ProviderKind,
    default_provider_config_path,
    load_provider_config,
    missing_provider_config_fields,
    normalize_provider_kind,
    provider_display_name,
    provider_setup_options,
    save_provider_config,
    validate_provider_setup_config,
)
from kagent.providers._llm.openai_compatible import (
    OpenAICompatibleProvider,
    build_llm_provider,
)


class FakeLLMProvider:
    def __init__(self, response_text: str, stream_chunks: Optional[List[str]] = None) -> None:
        self.response_text = response_text
        self.stream_chunks = list(stream_chunks) if stream_chunks is not None else [response_text]
        self.calls: List[Dict[str, str]] = []
        self.stream_calls: List[Dict[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        return self.response_text

    def stream_complete(self, system: str, user: str) -> Iterator[str]:
        self.stream_calls.append({"system": system, "user": user})
        yield from self.stream_chunks


class SequentialFakeLLMProvider:
    def __init__(self, response_texts: List[str]) -> None:
        if not response_texts:
            raise ValueError("response_texts must be non-empty")
        self.response_texts = list(response_texts)
        self.calls: List[Dict[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        if len(self.calls) <= len(self.response_texts):
            return self.response_texts[len(self.calls) - 1]
        return self.response_texts[-1]


__all__: List[str] = [
    "FakeLLMProvider",
    "LLMProviderConfig",
    "OpenAICompatibleProvider",
    "PROVIDER_CONFIG_SCHEMA_VERSION",
    "ProviderKind",
    "SequentialFakeLLMProvider",
    "build_llm_provider",
    "default_provider_config_path",
    "load_provider_config",
    "missing_provider_config_fields",
    "normalize_provider_kind",
    "provider_display_name",
    "provider_setup_options",
    "save_provider_config",
    "validate_provider_setup_config",
]
