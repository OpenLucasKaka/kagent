from pathlib import Path


def test_security_policy_documents_local_cli_controls():
    security = Path("SECURITY.md").read_text()

    for phrase in (
        "Supported Versions",
        "Reporting a Vulnerability",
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
