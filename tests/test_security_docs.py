from pathlib import Path

from kagent.runtime.policy import RuntimePolicy


def test_security_policy_documents_local_cli_controls():
    security = Path("SECURITY.md").read_text().lower()

    for phrase in (
        "supported versions",
        "reporting a vulnerability",
        "local workspace",
        "approval",
        "bounded shell",
        "bounded network",
        "secret redaction",
        "owner-only",
        "session state",
        "trace files",
        "path traversal",
        "symlink",
        "managed runtime integrity",
        "sha256",
    ):
        assert phrase in security


def test_security_policy_names_private_provider_and_state_boundaries():
    security = Path("SECURITY.md").read_text()

    assert "~/.kagent/config/provider.json" in security
    assert "~/.kagent/state/sessions/" in security
    assert "KAGENT_HOME" in security
    assert "0700" in security
    assert "0600" in security
    assert "API keys" in security
    assert "URL credentials" in security


def test_security_policy_matches_the_default_tool_allowlist():
    security = Path("SECURITY.md").read_text()
    normalized = " ".join(security.split())
    policy = RuntimePolicy()

    assert {"apply_patch", "workspace_write"} <= policy.allowed_tools
    assert {
        "http_request",
        "open_url",
        "open_app",
        "shell_command",
        "workspace_restore",
        "revert_patch",
    }.isdisjoint(policy.allowed_tools)
    assert "`apply_patch` and `workspace_write` are allowed" in normalized
    assert "path, transaction, and size constraints" in normalized
    assert "enter the approval flow when they are not in the active allowlist" in normalized
    assert "Risky effects require approval by default" not in security


def test_security_policy_distinguishes_state_symlinks_from_trace_replay():
    security = Path("SECURITY.md").read_text()
    normalized = " ".join(security.split()).lower()

    assert "session-memory and pending-approval readers and writers" in normalized
    assert "reject symlink files and symlink parents" in normalized
    assert "trace persistence" in normalized
    assert "`kagent-trace-replay` follows normal filesystem path resolution" in normalized
    assert "trusted, owner-controlled path" in normalized
    assert "Readers reject non-regular files, symlink targets" not in security
