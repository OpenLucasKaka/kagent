from pathlib import Path

CURRENT_PRODUCT_DOCS = (
    Path("README.md"),
    Path("docs/architecture.md"),
    Path("docs/operations.md"),
    Path("SECURITY.md"),
)

OBSOLETE_CURRENT_GUIDANCE = (
    "kagent-serve",
    "OpenAPI",
    "--classic",
    "--interactive",
    "--interactive-json",
    "--session-memory",
    "prompt_toolkit",
    "kagent-doctor",
    "Docker",
    "Kubernetes",
    "Prometheus",
    "Grafana",
    "production approval bundle",
    "production bundle",
    "rate limit",
    "idempotency",
    "runtime fleet",
    "Redis",
    "Milvus",
    "Kafka",
)


def test_readme_documents_the_two_supported_cli_paths():
    readme = Path("README.md").read_text()

    assert "bare `kagent` in a TTY" in readme
    assert "Ink terminal UI" in readme
    assert '`kagent "goal"`' in readme
    assert "one-shot automation" in readme
    assert "kagent.cli.stdio_runtime" in readme
    assert "JSONL" in readme
    assert "Python LangGraph runtime" in readme
    assert "local tools" in readme
    assert "runtime/presentation" in readme
    assert "no Python interactive fallback" in readme


def test_readme_documents_retained_local_product_capabilities():
    readme = Path("README.md").read_text()

    for phrase in (
        "provider setup",
        "approval",
        "cooperative cancellation",
        "steering",
        "local session memory",
        "KAGENT_HOME",
        "$PWD/.kagent",
        "kagent update --check",
        "kagent upgrade",
        "stable/latest",
        "beta/next",
        "immutable Python runtime",
        "kagent-metrics",
        "kagent-release-manifest",
        "kagent-trace-prune",
        "kagent-trace-replay",
    ):
        assert phrase in readme


def test_readme_lists_only_retained_console_scripts():
    readme = Path("README.md").read_text()
    console_scripts = {
        line.removeprefix("- `").removesuffix("`")
        for line in readme.splitlines()
        if line.startswith("- `kagent") and line.endswith("`")
    }

    assert console_scripts == {
        "kagent",
        "kagent-metrics",
        "kagent-release-manifest",
        "kagent-trace-prune",
        "kagent-trace-replay",
    }


def test_architecture_documents_only_the_interactive_and_one_shot_paths():
    architecture = Path("docs/architecture.md").read_text()

    assert "## Interactive TTY path" in architecture
    assert "## One-shot automation path" in architecture
    assert "src/kagent/cli/main.py" in architecture
    assert "one-shot, introspection, and provider configuration" in architecture
    assert "src/kagent/cli/stdio_runtime.py" in architecture
    assert "Ink adapter" in architecture
    assert "runtime/presentation" in architecture
    assert "run_request" in architecture
    assert "approval_response" in architecture
    assert "cancel_request" in architecture
    assert "steer_request" in architecture
    assert "runtime_ready" in architecture
    assert "run_progress" in architecture
    assert "presentation" in architecture


def test_current_product_docs_do_not_publish_removed_product_guidance():
    # Deliberately excludes historical docs/superpowers/**,
    # docs/iteration_log.md, and released CHANGELOG sections.
    for path in CURRENT_PRODUCT_DOCS:
        content = path.read_text()
        for phrase in OBSOLETE_CURRENT_GUIDANCE:
            assert phrase not in content, f"{path} still contains {phrase!r}"


def test_current_product_docs_do_not_publish_removed_session_commands():
    removed_commands = (
        "`/last`",
        "`/compact`",
        "`/json`",
        "`/trace`",
        "`/save-trace",
        "`/doctor`",
    )

    for path in CURRENT_PRODUCT_DOCS:
        content = path.read_text()
        for command in removed_commands:
            assert command not in content, f"{path} still contains {command!r}"


def test_changelog_records_cli_only_removals_without_rewriting_history():
    changelog = Path("CHANGELOG.md").read_text()
    unreleased = changelog.split("## 0.1.10", maxsplit=1)[0]

    assert "## Unreleased" in unreleased
    assert "### Removed" in unreleased
    assert "`kagent-serve`" in unreleased
    assert "deployment assets" in unreleased
    assert "external integrations and their tools" in unreleased
    assert "classic Python terminal UI" in unreleased
    assert "prompt_toolkit" in unreleased
    assert "## 0.1.10 - 2026-07-13" in changelog
    assert "Local HTTP service with `GET /health`" in changelog
