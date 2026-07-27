import json
import os
import subprocess
from pathlib import Path

from kagent import __version__


def test_continuous_iterate_writes_jsonl_metrics(tmp_path):
    log_path = tmp_path / "continuous.log"
    metrics_path = tmp_path / "metrics.jsonl"
    fake_check = tmp_path / "fake_check.sh"
    fake_check.write_text("#!/usr/bin/env sh\nset -eu\nexit 0\n")
    fake_check.chmod(0o755)
    env = os.environ.copy()
    env["KAGENT_CHECK_COMMAND"] = str(fake_check)

    subprocess.run(
        ["scripts/continuous_iterate.sh", "1", "1", str(log_path), str(metrics_path)],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )

    records = [json.loads(line) for line in metrics_path.read_text().splitlines() if line.strip()]
    assert len(records) == 1
    assert records[0]["iteration"] == 1
    assert records[0]["status"] == "passed"
    assert records[0]["checks_exit_code"] == 0
    assert int(records[0]["duration_seconds"]) >= 0


def test_continuous_iterate_records_failed_check_status(tmp_path):
    log_path = tmp_path / "continuous.log"
    metrics_path = tmp_path / "metrics.jsonl"
    fake_check = tmp_path / "fake_check.sh"
    fake_check.write_text("#!/usr/bin/env sh\nset -eu\nexit 1\n")
    fake_check.chmod(0o755)
    env = os.environ.copy()
    env["KAGENT_CHECK_COMMAND"] = str(fake_check)

    completed = subprocess.run(
        ["scripts/continuous_iterate.sh", "1", "1", str(log_path), str(metrics_path)],
        capture_output=True,
        text=True,
        env=env,
    )

    record = json.loads(metrics_path.read_text().strip())
    assert completed.returncode == 0
    assert record["status"] == "failed"
    assert record["checks_exit_code"] == 1


def test_continuous_iterate_uses_monotonic_clock_for_duration():
    script = Path("scripts/continuous_iterate.sh").read_text()

    assert "time.monotonic_ns()" in script
    assert "subprocess.run(command, shell=True" in script
    assert "max(0, (time.monotonic_ns() - started_nanos) // 1_000_000_000)" in script
    assert "$(((" not in script


def test_continuous_iterate_ignores_stale_evaluator_json(tmp_path):
    log_path = tmp_path / "continuous.log"
    metrics_path = tmp_path / "metrics.jsonl"
    eval_path = tmp_path / "eval.json"
    eval_path.write_text(json.dumps({"passed": 99, "failed": 0}) + "\n")
    fake_check = tmp_path / "fake_check.sh"
    fake_check.write_text("#!/usr/bin/env sh\nset -eu\nexit 1\n")
    fake_check.chmod(0o755)
    env = os.environ.copy()
    env["KAGENT_CHECK_COMMAND"] = str(fake_check)

    completed = subprocess.run(
        ["scripts/continuous_iterate.sh", "1", "1", str(log_path), str(metrics_path)],
        capture_output=True,
        text=True,
        env=env,
    )

    record = json.loads(metrics_path.read_text().strip())
    assert completed.returncode == 0
    assert record["status"] == "failed"
    assert "evaluator_passed" not in record


def test_run_checks_metrics_smoke_includes_slowest_case():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert '"checks_exit_code":0' in run_checks
    assert "kagent.ops.metrics" in run_checks
    assert "--output /tmp/kagent-metrics-summary-output.json" in run_checks
    assert "--require-recent-health healthy" in run_checks


def test_run_checks_smoke_exercises_cli_introspection():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "kagent --version" in run_checks
    assert "kagent-metrics" in run_checks
    assert "npm run check" in run_checks
    assert run_checks.index("npm run check") < run_checks.index("-m pytest")
    assert "KAGENT_LLM_CONFIG_PATH=/tmp/kagent-run-checks-provider-config.json" in run_checks
    assert "--runtime-plan" in run_checks
    assert "kagent.cli.stdio_runtime" in run_checks
    assert '"type":"run_request"' in run_checks
    assert '"type": "runtime_ready"' in run_checks
    assert '"type": "run_completed"' in run_checks
    assert "--session-memory /tmp/kagent-session-memory-dir/session-memory.json" in run_checks
    assert "/tmp/kagent-session-memory-smoke.json" in run_checks
    assert 'memory["schema_version"] != "2"' in run_checks
    assert "session memory missing compact field" in run_checks
    assert "unexpected session memory directory mode" in run_checks
    assert "session memory load did not tighten directory mode" in run_checks
    assert "unexpected session memory file mode" in run_checks
    assert "interactive runtime unexpectedly loaded unsafe session memory" in run_checks
    assert "session memory file must be owner-only" in run_checks
    assert "unsafe session memory unexpectedly emitted traceback" in run_checks
    assert "interactive runtime unexpectedly loaded symlink session memory" in run_checks
    assert "session memory file must not be a symlink" in run_checks
    assert "symlink session memory unexpectedly emitted traceback" in run_checks
    assert "interactive runtime unexpectedly saved through symlink session memory" in run_checks
    assert "symlink session memory save unexpectedly emitted traceback" in run_checks
    assert "interactive runtime unexpectedly used symlink session memory parent" in run_checks
    assert "/tmp/kagent-session-memory-parent-link/nested/session-memory.json" in run_checks
    assert "session memory path must not contain symlinks" in run_checks
    assert "symlink session memory parent unexpectedly emitted traceback" in run_checks
    assert "interactive memory leaked API key" in run_checks
    assert "interactive memory leaked bearer token" in run_checks
    assert "interactive memory leaked URL credentials" in run_checks
    assert "interactive memory missing redaction marker" in run_checks


def test_run_checks_covers_only_retained_product_surface():
    run_checks = Path("scripts/run_checks.sh").read_text()

    for marker in (
        "npm run check",
        "-m pytest",
        "-m ruff check",
        "-m compileall -q src tests",
        "kagent --version",
        '"capture hello"',
        "--runtime-plan",
        "--session-memory /tmp/kagent-session-memory-dir/session-memory.json",
        "kagent.ops.metrics",
        "kagent-metrics",
        "kagent-trace-prune",
        "--runtime-only",
        "kagent-trace-replay",
        "kagent-release-manifest",
        "/tmp/kagent-wheel-install-venv",
    ):
        assert marker in run_checks

    for removed_marker in (
        "kagent-" + "serve",
        "kagent-doctor",
        "kagent-release-evidence",
        "KAGENT_" + "SERVICE_",
        "smoke_service.sh",
        "smoke_internal_runtime.sh",
        "smoke_real_llm_runtime.sh",
        "production_readiness_audit.py",
        "production_approval_bundle.sh",
    ):
        assert removed_marker not in run_checks


def test_run_checks_smoke_exercises_cli_output_file():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "--output" in run_checks


def test_run_checks_includes_ruff_lint_gate():
    run_checks = Path("scripts/run_checks.sh").read_text()
    pyproject = Path("pyproject.toml").read_text()

    assert "-m ruff check" in run_checks
    assert "ruff" in pyproject


def test_run_checks_editable_install_avoids_build_isolation_network_fetch():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "-m pip install --no-build-isolation -e '.[dev]'" in run_checks


def test_run_checks_uses_isolated_pycache_for_compileall():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "PYTHONPYCACHEPREFIX=/tmp/kagent-pycache" in run_checks
    assert "-m compileall -q src tests" in run_checks


def test_run_checks_builds_release_wheel():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "-m pip wheel" in run_checks
    assert "--no-deps" in run_checks
    assert "--no-build-isolation" in run_checks
    assert "/tmp/kagent-wheelhouse" in run_checks
    assert f"kagent-{__version__}-*.whl" in run_checks
    assert "kagent-release-manifest" in run_checks
    assert "/tmp/kagent-release-manifest.json" in run_checks
    assert "--verify /tmp/kagent-release-manifest.json" in run_checks
    assert "/tmp/kagent-release-manifest-invalid.json" in run_checks
    assert "invalid release manifest JSON" in run_checks
    assert "release manifest unexpectedly emitted traceback for invalid JSON" in run_checks
    assert "/tmp/kagent-release-manifest-missing-path.json" in run_checks
    assert "artifact path missing" in run_checks
    assert "/tmp/kagent-release-manifest-invalid-path.json" in run_checks
    assert "artifact path invalid" in run_checks
    assert "/tmp/kagent-release-manifest-directory-path.json" in run_checks
    assert "artifact is not a file" in run_checks
    assert '"sha256"' in run_checks


def test_run_checks_builds_isolated_release_wheel():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "/tmp/kagent-isolated-wheelhouse" in run_checks
    assert "/tmp/kagent-isolated-wheel-build.log" in run_checks


def test_run_checks_has_offline_fallback_for_isolated_wheel_build():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "/tmp/kagent-isolated-wheel-build-fallback.log" in run_checks
    assert "isolated wheel build failed; retrying without build isolation" in run_checks
    assert "--no-build-isolation . -w /tmp/kagent-isolated-wheelhouse" in run_checks


def test_run_checks_installs_built_wheel_in_clean_venv():
    run_checks = Path("scripts/run_checks.sh").read_text()
    expected_scripts_block = """expected_scripts = [
    "kagent",
    "kagent-metrics",
    "kagent-release-manifest",
    "kagent-trace-prune",
    "kagent-trace-replay",
]"""

    assert "-m pip install --no-build-isolation -e '.[dev]'" in run_checks
    assert "-m pip wheel --no-deps --no-build-isolation . -w /tmp/kagent-wheelhouse" in run_checks
    assert f"kagent-{__version__}-*.whl" in run_checks
    assert "--verify /tmp/kagent-release-manifest.json" in run_checks
    assert "isolated wheel build failed; retrying without build isolation" in run_checks
    assert "-m pip install --no-deps /tmp/kagent-wheelhouse/" in run_checks
    assert expected_scripts_block in run_checks
    assert "console_scripts != expected_scripts" in run_checks


def test_run_checks_smokes_trace_prune_dry_run_and_delete():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "/tmp/kagent-trace-prune-smoke" in run_checks
    assert "kagent-trace-prune" in run_checks
    assert "/tmp/kagent-trace-prune-dry-run.json" in run_checks
    assert "/tmp/kagent-trace-prune-delete.json" in run_checks
    assert "/tmp/kagent-runtime-trace-prune-dry-run.json" in run_checks
    assert "/tmp/kagent-runtime-trace-prune-delete.json" in run_checks
    assert "--max-age-days 1" in run_checks
    assert "--runtime-only" in run_checks
    assert "--delete" in run_checks
    assert "--fail-on-errors" in run_checks
    assert 'str(deleted["deleted"]) != "1"' in run_checks
    assert 'runtime_dry_run["protected_pending"] != 1' in run_checks
    assert 'runtime_deleted["matched_by_status"] != {"done": "1"}' in run_checks


def test_run_checks_smokes_trace_replay_redacted_summary():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "/tmp/kagent-trace-replay.json" in run_checks
    assert "kagent-trace-replay" in run_checks
    assert "/tmp/kagent-trace-replay-summary.json" in run_checks
    assert '"tool_counts"] != {"apply_patch": "1", "read_file": "1"}' in run_checks
    assert 'summary["changed_files"][0]["operation"] != "move"' in run_checks
    assert 'summary["changed_files"][0]["previous_path"] != "docs/plan.md"' in run_checks
    assert 'len(str(summary["changed_files"][0]["sha256"])) != 64' in run_checks
    assert 'summary["progress_event_count"] != "4"' in run_checks
    assert "trace replay leaked read_file content" in run_checks
    assert "trace replay leaked action input patch" in run_checks
    assert "trace replay leaked progress metadata" in run_checks


def test_run_checks_cleans_local_build_metadata_on_exit():
    run_checks = Path("scripts/run_checks.sh").read_text()

    assert "cleanup_local_build_artifacts" in run_checks
    assert "trap cleanup_local_build_artifacts EXIT" in run_checks
    assert "rm -rf build dist *.egg-info src/*.egg-info" in run_checks
