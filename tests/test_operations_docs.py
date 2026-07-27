from pathlib import Path


def test_operations_runbook_is_for_local_cli_operation():
    readme = Path("README.md").read_text()
    runbook = Path("docs/operations.md").read_text()

    assert "docs/operations.md" in readme
    for phrase in (
        "Daily local checks",
        "scripts/run_checks.sh",
        "Continuous iteration",
        "scripts/continuous_iterate.sh",
        "Local metrics",
        "kagent-metrics",
        "local artifacts",
        "KAGENT_HOME",
        "npm managed runtime",
        "stable/latest",
        "beta/next",
        "kagent update --check",
        "kagent upgrade",
        "Ink terminal",
        '`kagent "goal"`',
        "JSONL protocol",
        "run_request",
        "approval_response",
        "cancel_request",
        "steer_request",
        "runtime/presentation",
        "kagent-trace-prune",
        "kagent-trace-replay",
        "kagent-release-manifest",
    ):
        assert phrase in runbook


def test_operations_runbook_documents_local_failure_triage():
    runbook = Path("docs/operations.md").read_text()

    assert "Failure triage" in runbook
    assert "Ink startup failure" in runbook
    assert "no Python interactive fallback" in runbook
    assert "provider_not_configured" in runbook
    assert "runtime_unavailable" in runbook
    assert "owner-only" in runbook
    assert "--fail-on-errors" in runbook
    assert "--verify" in runbook


def test_jsonl_startup_documents_success_and_initialization_failure_events():
    runbook = Path("docs/operations.md").read_text()
    normalized = " ".join(runbook.split())

    assert "Successful initialization emits `runtime_ready` first" in normalized
    assert "Initialization failure emits `runtime_unavailable` and exits" in normalized
    assert "It emits `runtime_ready` first" not in runbook


def test_local_state_docs_distinguish_symlink_protected_state_from_trace_paths():
    runbook = Path("docs/operations.md").read_text()
    normalized = " ".join(runbook.split())

    assert (
        "Session-memory and pending-approval paths reject symlink files and parents"
        in normalized
    )
    assert "trusted, owner-controlled paths" in normalized
    assert "normal filesystem path resolution" in normalized
    assert "The session files and trace files are owner-only" not in runbook
    assert "symlink layouts are rejected" not in runbook
