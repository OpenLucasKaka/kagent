"""Own provider configuration, precedence, validation, and persistence."""

from __future__ import annotations

import json
import os
import stat
import urllib.parse
from dataclasses import dataclass
from enum import Enum
from os import environ
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from kagent.utils.paths import kagent_config_path

PROVIDER_CONFIG_SCHEMA_VERSION = "1"


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    value = env.get(name)
    if value in {None, ""}:
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name)
    if value in {None, ""}:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


class ProviderKind(str, Enum):
    OPENAI_COMPATIBLE = "openai_compatible"
    DEEPSEEK = "deepseek"
    QWEN_OPENAI_COMPATIBLE = "qwen_openai_compatible"
    OLLAMA_OPENAI_COMPATIBLE = "ollama_openai_compatible"


@dataclass(frozen=True)
class LLMProviderConfig:
    provider: ProviderKind = ProviderKind.OPENAI_COMPATIBLE
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: float = 30.0
    max_retries: int = 2
    retry_backoff_seconds: float = 0.25

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "LLMProviderConfig":
        source = env if env is not None else environ
        base_url = source.get("KAGENT_LLM_BASE_URL", cls.base_url)
        model = source.get("KAGENT_LLM_MODEL", cls.model)
        return cls(
            provider=_provider_from_env(source, base_url=base_url, model=model),
            base_url=base_url,
            api_key=source.get("KAGENT_LLM_API_KEY", cls.api_key),
            model=model,
            timeout_seconds=_env_float(
                source,
                "KAGENT_LLM_TIMEOUT_SECONDS",
                cls.timeout_seconds,
            ),
            max_retries=_env_int(
                source,
                "KAGENT_LLM_MAX_RETRIES",
                cls.max_retries,
            ),
            retry_backoff_seconds=_env_float(
                source,
                "KAGENT_LLM_RETRY_BACKOFF_SECONDS",
                cls.retry_backoff_seconds,
            ),
        )

    @classmethod
    def from_sources(
        cls,
        env: Optional[Mapping[str, str]] = None,
        config_path: str = "",
    ) -> "LLMProviderConfig":
        source = env if env is not None else environ
        file_config = load_provider_config(config_path or default_provider_config_path(source))
        merged = {
            "KAGENT_LLM_PROVIDER": file_config.provider.value,
            "KAGENT_LLM_BASE_URL": file_config.base_url,
            "KAGENT_LLM_API_KEY": file_config.api_key,
            "KAGENT_LLM_MODEL": file_config.model,
            "KAGENT_LLM_TIMEOUT_SECONDS": str(file_config.timeout_seconds),
            "KAGENT_LLM_MAX_RETRIES": str(file_config.max_retries),
            "KAGENT_LLM_RETRY_BACKOFF_SECONDS": str(file_config.retry_backoff_seconds),
        }
        for key, value in source.items():
            if key.startswith("KAGENT_LLM_") and value != "":
                merged[key] = value
        provider_overridden = bool(source.get("KAGENT_LLM_PROVIDER", "").strip())
        endpoint_overridden = bool(
            source.get("KAGENT_LLM_BASE_URL", "").strip()
            or source.get("KAGENT_LLM_MODEL", "").strip()
        )
        if endpoint_overridden and not provider_overridden:
            merged["KAGENT_LLM_PROVIDER"] = ""
        return cls.from_env(merged)

    def redacted_snapshot(self) -> Dict[str, str]:
        provider = self.provider.value if self.base_url and self.model else "unconfigured"
        display_name = (
            provider_display_name(self.provider) if self.base_url and self.model else "Unconfigured"
        )
        base_url_configured = bool(self.base_url)
        return {
            "llm_provider": provider,
            "llm_provider_display_name": display_name,
            "llm_base_url": "configured" if base_url_configured else "",
            "llm_base_url_configured": str(base_url_configured).lower(),
            "llm_model": self.model,
            "llm_api_key_configured": str(bool(self.api_key)).lower(),
            "llm_timeout_seconds": str(self.timeout_seconds),
            "llm_max_retries": str(self.max_retries),
            "llm_retry_backoff_seconds": str(self.retry_backoff_seconds),
        }

    def __post_init__(self) -> None:
        object.__setattr__(self, "provider", normalize_provider_kind(self.provider))
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        if self.retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds must be non-negative")


def default_provider_config_path(env: Optional[Mapping[str, str]] = None) -> str:
    source = env if env is not None else environ
    if source.get("KAGENT_LLM_CONFIG_PATH"):
        return source["KAGENT_LLM_CONFIG_PATH"]
    return str(kagent_config_path("provider.json", source))


def load_provider_config(path: str = "") -> LLMProviderConfig:
    config_path = Path(path or default_provider_config_path())
    if not config_path.exists():
        return LLMProviderConfig()
    _validate_provider_config_path_for_read(config_path)
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("provider config must be a JSON object")
    if str(payload.get("schema_version", "")) != PROVIDER_CONFIG_SCHEMA_VERSION:
        raise ValueError("provider config schema_version is unsupported")
    provider = normalize_provider_kind(str(payload.get("provider", "openai_compatible")))
    return LLMProviderConfig(
        provider=provider,
        base_url=str(payload.get("base_url", "")),
        api_key=str(payload.get("api_key", "")),
        model=str(payload.get("model", "")),
        timeout_seconds=float(payload.get("timeout_seconds", LLMProviderConfig.timeout_seconds)),
        max_retries=int(payload.get("max_retries", LLMProviderConfig.max_retries)),
        retry_backoff_seconds=float(
            payload.get(
                "retry_backoff_seconds",
                LLMProviderConfig.retry_backoff_seconds,
            )
        ),
    )


def save_provider_config(config: LLMProviderConfig, path: str = "") -> str:
    config_path = Path(path or default_provider_config_path())
    _validate_provider_config_path_for_write(config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(config_path.parent, 0o700)
    payload = {
        "schema_version": PROVIDER_CONFIG_SCHEMA_VERSION,
        "provider": config.provider.value,
        "base_url": config.base_url,
        "api_key": config.api_key,
        "model": config.model,
        "timeout_seconds": config.timeout_seconds,
        "max_retries": config.max_retries,
        "retry_backoff_seconds": config.retry_backoff_seconds,
    }
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(config_path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.chmod(config_path, 0o600)
    return str(config_path)


def normalize_provider_kind(value: object) -> ProviderKind:
    if isinstance(value, ProviderKind):
        return value
    normalized = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "": ProviderKind.OPENAI_COMPATIBLE,
        "openai": ProviderKind.OPENAI_COMPATIBLE,
        "openai_compatible": ProviderKind.OPENAI_COMPATIBLE,
        "openai-compatible": ProviderKind.OPENAI_COMPATIBLE,
        "deepseek": ProviderKind.DEEPSEEK,
        "qwen": ProviderKind.QWEN_OPENAI_COMPATIBLE,
        "dashscope": ProviderKind.QWEN_OPENAI_COMPATIBLE,
        "qwen_openai_compatible": ProviderKind.QWEN_OPENAI_COMPATIBLE,
        "qwen-compatible": ProviderKind.QWEN_OPENAI_COMPATIBLE,
        "ollama": ProviderKind.OLLAMA_OPENAI_COMPATIBLE,
        "ollama_openai_compatible": ProviderKind.OLLAMA_OPENAI_COMPATIBLE,
    }
    if normalized in aliases:
        return aliases[normalized]
    try:
        return ProviderKind(normalized)
    except ValueError as exc:
        raise ValueError(f"unsupported llm provider: {value}") from exc


def provider_display_name(provider: object) -> str:
    try:
        kind = normalize_provider_kind(provider)
    except ValueError:
        kind = ProviderKind.OPENAI_COMPATIBLE
    names = {
        ProviderKind.OPENAI_COMPATIBLE: "OpenAI-compatible",
        ProviderKind.DEEPSEEK: "DeepSeek",
        ProviderKind.QWEN_OPENAI_COMPATIBLE: "Qwen",
        ProviderKind.OLLAMA_OPENAI_COMPATIBLE: "Ollama",
    }
    return names[kind]


def provider_setup_options() -> List[Dict[str, object]]:
    return [
        {
            "provider": ProviderKind.OPENAI_COMPATIBLE,
            "label": "OpenAI-compatible / custom",
            "base_url": "",
            "model": "",
            "api_key_required": False,
        },
    ]


def missing_provider_config_fields(config: LLMProviderConfig) -> List[str]:
    missing = []
    if not config.base_url.strip():
        missing.append("KAGENT_LLM_BASE_URL")
    if not config.model.strip():
        missing.append("KAGENT_LLM_MODEL")
    if (
        config.provider
        in {
            ProviderKind.QWEN_OPENAI_COMPATIBLE,
            ProviderKind.DEEPSEEK,
        }
        and not config.api_key.strip()
    ):
        missing.append("KAGENT_LLM_API_KEY")
    return missing


def validate_provider_setup_config(config: LLMProviderConfig) -> None:
    if not config.base_url.strip():
        raise ValueError("base_url is required")
    endpoint = urllib.parse.urlsplit(config.base_url)
    if endpoint.scheme not in {"http", "https"} or not endpoint.netloc:
        raise ValueError("base_url must be an absolute http or https URL")
    if not config.model.strip():
        raise ValueError("model is required")
    if (
        config.provider
        in {
            ProviderKind.QWEN_OPENAI_COMPATIBLE,
            ProviderKind.DEEPSEEK,
        }
        and not config.api_key.strip()
    ):
        raise ValueError("api_key is required for this provider")


def _provider_from_env(
    env: Mapping[str, str],
    *,
    base_url: str,
    model: str,
) -> ProviderKind:
    explicit = env.get("KAGENT_LLM_PROVIDER", "")
    if explicit.strip():
        return normalize_provider_kind(explicit)
    return ProviderKind.OPENAI_COMPATIBLE


def _validate_provider_config_path_for_read(path: Path) -> None:
    _reject_symlink_path(path)
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode != 0o600:
        raise ValueError("provider config file must be owner-only")


def _validate_provider_config_path_for_write(path: Path) -> None:
    _reject_symlink_path(path)
    if path.parent.exists():
        _reject_symlink_path(path.parent)
        os.chmod(path.parent, 0o700)
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode != 0o600:
            raise ValueError("provider config file must be owner-only")


def _reject_symlink_path(path: Path) -> None:
    current = Path(path.anchor or ".")
    parts = path.parts[1:] if path.is_absolute() else path.parts
    for part in parts:
        current = current / part
        if current.is_symlink():
            if current.parent == Path(current.anchor) and current.lstat().st_uid == 0:
                continue
            raise ValueError("provider config path must not contain symlinks")
