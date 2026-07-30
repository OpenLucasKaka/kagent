from __future__ import annotations

import os
import sys


class RuntimeProviderConfigError(ValueError):
    pass


def runtime_provider_config_message(missing: list[str]) -> str:
    missing_list = ", ".join(missing)
    return (
        "kagent runtime provider is not configured.\n"
        f"Missing: {missing_list}\n\n"
        "Fastest setup:\n"
        "  kagent --configure\n\n"
        "Or set the provider in your shell, then run kagent again:\n"
        "  export KAGENT_LLM_PROVIDER='openai_compatible'\n"
        "  export KAGENT_LLM_BASE_URL='https://your-openai-compatible-endpoint/v1'\n"
        "  export KAGENT_LLM_MODEL='your-model'\n"
        "  export KAGENT_LLM_API_KEY='your-api-key'\n\n"
        "Provider can be openai_compatible, deepseek, qwen, or ollama.\n\n"
        "For a local LLM-free smoke test, run:\n"
        "  kagent 'capture hello' --runtime-plan "
        '\'{"actions":[],"final_answer":"captured hello"}\''
    )


def runtime_ui_color_enabled() -> bool:
    return (
        sys.stdout.isatty()
        and "NO_COLOR" not in os.environ
        and os.environ.get("TERM", "") != "dumb"
    )


def runtime_setup_message(*, config_path: str, color: bool = False) -> str:
    return "\n".join(
        [
            _color("kagent setup", "bold", enabled=color),
            "  Configure your provider once.",
            _color(
                "Choose a provider once, then kagent opens directly next time.",
                "dim",
                enabled=color,
            ),
            "",
            f"Config  {config_path}",
        ]
    )


def _color(text: str, style: str, *, enabled: bool) -> str:
    if not enabled:
        return text
    codes = {"bold": "1", "dim": "2"}
    code = codes.get(style)
    if not code:
        return text
    return f"\033[{code}m{text}\033[0m"


__all__ = [
    "RuntimeProviderConfigError",
    "runtime_provider_config_message",
    "runtime_setup_message",
    "runtime_ui_color_enabled",
]
