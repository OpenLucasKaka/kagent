#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")/.."

export KAGENT_LLM_CONFIG_PATH=/tmp/kagent-run-checks-provider-config.json

cleanup_local_build_artifacts() {
    rm -rf build dist *.egg-info src/*.egg-info
    rm -f "$KAGENT_LLM_CONFIG_PATH"
}
trap cleanup_local_build_artifacts EXIT

PYTHONWARNINGS=ignore .venv/bin/python -m pip install --no-build-isolation -e '.[dev]' >/tmp/kagent-install.log
if command -v npm >/dev/null 2>&1; then
    npm run check >/tmp/kagent-npm-check.log
fi
PYTHONWARNINGS=ignore .venv/bin/python -m pytest
PYTHONWARNINGS=ignore .venv/bin/python -m ruff check src tests
rm -rf /tmp/kagent-pycache
PYTHONPYCACHEPREFIX=/tmp/kagent-pycache PYTHONWARNINGS=ignore .venv/bin/python -m compileall -q src tests
PYTHONWARNINGS=ignore .venv/bin/kagent --version >/tmp/kagent-entrypoint-version.json
PYTHONWARNINGS=ignore .venv/bin/python -m kagent.cli --version >/tmp/kagent-version.json
PYTHONWARNINGS=ignore .venv/bin/python -m kagent.cli \
    "capture hello" \
    --runtime-plan '{"actions":[],"final_answer":"captured hello"}' \
    >/tmp/kagent-smoke.json
printf '%s\n' '{"type":"run_request","goal":"capture hello","runtime_plan":"{\"actions\":[],\"final_answer\":\"jsonl hello\"}"}' \
    | PYTHONWARNINGS=ignore .venv/bin/python -m kagent.cli.stdio_runtime \
    >/tmp/kagent-stdio-runtime.jsonl
grep '"type": "runtime_ready"' /tmp/kagent-stdio-runtime.jsonl >/dev/null
grep '"type": "run_completed"' /tmp/kagent-stdio-runtime.jsonl >/dev/null
rm -rf /tmp/kagent-session-memory-dir
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json
import stat
from pathlib import Path

from kagent.cli.memory import load_runtime_session_memory, save_runtime_session_memory

memory_path = Path("/tmp/kagent-session-memory-dir/session-memory.json")
api_key = "sk-local-memory-secret"
save_runtime_session_memory(
    str(memory_path),
    [
        {
            "user": f"记住 {api_key} 和 https://user:pass@example.com/v1",
            "assistant": "Authorization: Bearer local-memory-token",
        }
    ],
)
loaded = load_runtime_session_memory(str(memory_path), max_turns=12)
payload = json.loads(memory_path.read_text(encoding="utf-8"))
directory_mode = stat.S_IMODE(memory_path.parent.stat().st_mode)
file_mode = stat.S_IMODE(memory_path.stat().st_mode)
if (
    payload["schema_version"] != "2"
    or len(loaded.turns) != 1
    or api_key in memory_path.read_text(encoding="utf-8")
    or "[REDACTED_API_KEY]" not in loaded.turns[0]["user"]
    or "Authorization: Bearer [REDACTED_TOKEN]" not in loaded.turns[0]["assistant"]
    or directory_mode != 0o700
    or file_mode != 0o600
):
    raise SystemExit(f"unexpected local memory smoke: {payload}")
PY
printf '{"iteration":1,"duration_seconds":"1","status":"passed","checks_exit_code":0}\n' >/tmp/kagent-metrics.jsonl
PYTHONWARNINGS=ignore .venv/bin/python -m kagent.ops.metrics /tmp/kagent-metrics.jsonl --output /tmp/kagent-metrics-summary-output.json >/tmp/kagent-metrics-summary.json
PYTHONWARNINGS=ignore .venv/bin/kagent-metrics /tmp/kagent-metrics.jsonl --require-recent-health healthy >/tmp/kagent-entrypoint-metrics-summary.json
rm -rf /tmp/kagent-trace-prune-smoke
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import os
from pathlib import Path

trace_dir = Path("/tmp/kagent-trace-prune-smoke")
trace_dir.mkdir(parents=True)
old_trace = trace_dir / "old.json"
fresh_trace = trace_dir / "fresh.json"
note = trace_dir / "old.txt"
old_trace.write_text("{}\n", encoding="utf-8")
fresh_trace.write_text("{}\n", encoding="utf-8")
note.write_text("keep\n", encoding="utf-8")
os.utime(old_trace, (1_000.0, 1_000.0))
os.utime(fresh_trace, (4_102_444_800.0, 4_102_444_800.0))
os.utime(note, (1_000.0, 1_000.0))
PY
PYTHONWARNINGS=ignore .venv/bin/kagent-trace-prune \
    /tmp/kagent-trace-prune-smoke \
    --max-age-days 1 \
    --fail-on-errors \
    >/tmp/kagent-trace-prune-dry-run.json
PYTHONWARNINGS=ignore .venv/bin/kagent-trace-prune \
    /tmp/kagent-trace-prune-smoke \
    --max-age-days 1 \
    --delete \
    --fail-on-errors \
    >/tmp/kagent-trace-prune-delete.json
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json
import os
from pathlib import Path

trace_dir = Path("/tmp/kagent-trace-prune-smoke")
dry_run = json.load(open("/tmp/kagent-trace-prune-dry-run.json", encoding="utf-8"))
deleted = json.load(open("/tmp/kagent-trace-prune-delete.json", encoding="utf-8"))
if dry_run["dry_run"] is not True or dry_run["deleted"] != 0 or dry_run["matched"] != 1:
    raise SystemExit(f"unexpected trace prune dry-run summary: {dry_run}")
if deleted["dry_run"] is not False or deleted["deleted"] != 1:
    raise SystemExit(f"unexpected trace prune delete summary: {deleted}")
if (trace_dir / "old.json").exists():
    raise SystemExit("old trace was not pruned")
if not (trace_dir / "fresh.json").exists():
    raise SystemExit("fresh trace was pruned")
if not (trace_dir / "old.txt").exists():
    raise SystemExit("non-json trace sidecar was pruned")
if str(deleted["deleted"]) != "1":
    raise SystemExit("deleted count mismatch")
runtime_done = trace_dir / "runtime-done.json"
runtime_pending = trace_dir / "runtime-pending.json"
runtime_legacy = trace_dir / "runtime-legacy.json"
runtime_done.write_text(
    '{"trace_type":"codex_runtime","run_id":"runtime-done","status":"done"}\n',
    encoding="utf-8",
)
runtime_pending.write_text(
    '{"trace_type":"codex_runtime","run_id":"runtime-pending","status":"requires_approval"}\n',
    encoding="utf-8",
)
runtime_legacy.write_text(
    '{"run_id":"runtime-legacy","status":"done"}\n',
    encoding="utf-8",
)
for path in [runtime_done, runtime_pending, runtime_legacy]:
    os.utime(path, (1_000.0, 1_000.0))
PY
PYTHONWARNINGS=ignore .venv/bin/kagent-trace-prune \
    /tmp/kagent-trace-prune-smoke \
    --max-age-days 1 \
    --runtime-only \
    --fail-on-errors \
    >/tmp/kagent-runtime-trace-prune-dry-run.json
PYTHONWARNINGS=ignore .venv/bin/kagent-trace-prune \
    /tmp/kagent-trace-prune-smoke \
    --max-age-days 1 \
    --runtime-only \
    --delete \
    --fail-on-errors \
    >/tmp/kagent-runtime-trace-prune-delete.json
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json
from pathlib import Path

trace_dir = Path("/tmp/kagent-trace-prune-smoke")
runtime_dry_run = json.load(open("/tmp/kagent-runtime-trace-prune-dry-run.json", encoding="utf-8"))
runtime_deleted = json.load(open("/tmp/kagent-runtime-trace-prune-delete.json", encoding="utf-8"))
if runtime_dry_run["dry_run"] is not True or runtime_dry_run["matched"] != 1:
    raise SystemExit(f"unexpected runtime trace prune dry-run summary: {runtime_dry_run}")
if runtime_dry_run["protected_pending"] != 1:
    raise SystemExit(f"pending runtime trace was not protected: {runtime_dry_run}")
if runtime_deleted["dry_run"] is not False or runtime_deleted["deleted"] != 1:
    raise SystemExit(f"unexpected runtime trace prune delete summary: {runtime_deleted}")
if runtime_deleted["matched_by_status"] != {"done": "1"}:
    raise SystemExit(f"unexpected runtime status match counts: {runtime_deleted}")
if (trace_dir / "runtime-done.json").exists():
    raise SystemExit("old terminal runtime trace was not pruned")
if not (trace_dir / "runtime-pending.json").exists():
    raise SystemExit("pending runtime trace was pruned")
if not (trace_dir / "runtime-legacy.json").exists():
    raise SystemExit("non-runtime trace was pruned by runtime-only mode")
PY
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json
from pathlib import Path

trace_path = Path("/tmp/kagent-trace-replay.json")
trace_path.write_text(
    json.dumps(
        {
            "trace_type": "codex_runtime",
            "run_id": "runtime-replay",
            "status": "done",
            "goal": "update plan",
            "duration_seconds": "1.5000",
            "iteration_count": "1",
            "max_iterations": "3",
            "progress_events": [
                {"type": "planner_started", "iteration": "1"},
                {"type": "planner_completed", "action_count": "2"},
                {
                    "type": "tool_started",
                    "tool": "read_file",
                    "action_id": "step-1",
                    "secret": "secret progress metadata should not replay",
                },
                {"type": "tool_completed", "tool": "read_file", "status": "ok"},
            ],
            "observations": [
                {
                    "action_id": "step-1",
                    "tool": "read_file",
                    "status": "ok",
                    "output": {
                        "path": "docs/plan.md",
                        "content": "secret body should not replay",
                        "bytes": 29,
                        "truncated": False,
                        "sha256": "a" * 64,
                    },
                },
                {
                    "action_id": "step-2",
                    "tool": "apply_patch",
                    "status": "ok",
                    "output": {
                        "changed_files": [
                            {
                                "path": "docs/final-plan.md",
                                "previous_path": "docs/plan.md",
                                "operation": "move",
                                "bytes": 22,
                                "sha256": "b" * 64,
                            }
                        ],
                        "file_count": 1,
                    },
                },
            ],
            "plans": [
                {
                    "actions": [
                        {
                            "id": "step-2",
                            "tool": "apply_patch",
                            "input": {"patch": "secret patch should not replay"},
                        }
                    ]
                }
            ],
        }
    )
    + "\n",
    encoding="utf-8",
)
PY
PYTHONWARNINGS=ignore .venv/bin/kagent-trace-replay \
    /tmp/kagent-trace-replay.json \
    >/tmp/kagent-trace-replay-summary.json
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json

summary_text = open(
    "/tmp/kagent-trace-replay-summary.json", encoding="utf-8"
).read()
summary = json.loads(summary_text)
if summary["tool_counts"] != {"apply_patch": "1", "read_file": "1"}:
    raise SystemExit(f"unexpected trace replay tool counts: {summary}")
if summary["changed_files"][0]["operation"] != "move":
    raise SystemExit(f"unexpected trace replay changed files: {summary}")
if summary["changed_files"][0]["previous_path"] != "docs/plan.md":
    raise SystemExit(f"unexpected trace replay changed files: {summary}")
if len(str(summary["changed_files"][0]["sha256"])) != 64:
    raise SystemExit(f"unexpected trace replay changed file digest: {summary}")
if summary["progress_event_count"] != "4":
    raise SystemExit(f"unexpected trace replay progress count: {summary}")
if "secret body should not replay" in summary_text:
    raise SystemExit("trace replay leaked read_file content")
if "secret patch should not replay" in summary_text:
    raise SystemExit("trace replay leaked action input patch")
if "secret progress metadata should not replay" in summary_text:
    raise SystemExit("trace replay leaked progress metadata")
PY
rm -rf /tmp/kagent-wheelhouse
PYTHONWARNINGS=ignore .venv/bin/python -m pip wheel --no-deps --no-build-isolation . -w /tmp/kagent-wheelhouse >/tmp/kagent-wheel-build.log
ls /tmp/kagent-wheelhouse/kagent-0.1.11-*.whl >/dev/null
PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    /tmp/kagent-wheelhouse/kagent-0.1.11-*.whl \
    --output /tmp/kagent-release-manifest.json \
    >/tmp/kagent-release-manifest.stdout.json
PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    --verify /tmp/kagent-release-manifest.json \
    >/tmp/kagent-release-manifest-verify.json
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json

manifest = json.load(open("/tmp/kagent-release-manifest.json", encoding="utf-8"))
if manifest["package"] != "kagent":
    raise SystemExit("release manifest package mismatch")
if manifest["version"] != "0.1.11":
    raise SystemExit("release manifest version mismatch")
if manifest["artifact_count"] != "1":
    raise SystemExit("release manifest artifact count mismatch")
artifact = manifest["artifacts"][0]
if len(artifact["sha256"]) != 64:
    raise SystemExit("release manifest sha256 length mismatch")
if int(artifact["size_bytes"]) <= 0:
    raise SystemExit("release manifest artifact size mismatch")
PY
printf '{not-json' >/tmp/kagent-release-manifest-invalid.json
if PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    --verify /tmp/kagent-release-manifest-invalid.json \
    >/tmp/kagent-release-manifest-invalid.stdout \
    2>/tmp/kagent-release-manifest-invalid.stderr; then
    echo "release manifest unexpectedly passed with invalid JSON" >&2
    exit 1
fi
grep "invalid release manifest JSON" \
    /tmp/kagent-release-manifest-invalid.stderr >/dev/null
if grep "Traceback" /tmp/kagent-release-manifest-invalid.stderr >/dev/null; then
    echo "release manifest unexpectedly emitted traceback for invalid JSON" >&2
    exit 1
fi
printf '{"package":"kagent","version":"0.1.11","artifact_count":"1","artifacts":[{"sha256":"abc","size_bytes":"123"}]}\n' >/tmp/kagent-release-manifest-missing-path.json
if PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    --verify /tmp/kagent-release-manifest-missing-path.json \
    >/tmp/kagent-release-manifest-missing-path.stdout \
    2>/tmp/kagent-release-manifest-missing-path.stderr; then
    echo "release manifest unexpectedly passed with a missing artifact path" >&2
    exit 1
fi
grep "artifact path missing" \
    /tmp/kagent-release-manifest-missing-path.stdout >/dev/null
if grep "Traceback" /tmp/kagent-release-manifest-missing-path.stderr >/dev/null; then
    echo "release manifest unexpectedly emitted traceback for missing artifact path" >&2
    exit 1
fi
PYTHONWARNINGS=ignore .venv/bin/python - <<'PY'
import json

manifest = {
    "package": "kagent",
    "version": "0.1.11",
    "artifact_count": "1",
    "artifacts": [
        {
            "path": "bad\x00path",
            "sha256": "abc",
            "size_bytes": "123",
        }
    ],
}
with open("/tmp/kagent-release-manifest-invalid-path.json", "w", encoding="utf-8") as handle:
    json.dump(manifest, handle)
    handle.write("\n")
PY
if PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    --verify /tmp/kagent-release-manifest-invalid-path.json \
    >/tmp/kagent-release-manifest-invalid-path.stdout \
    2>/tmp/kagent-release-manifest-invalid-path.stderr; then
    echo "release manifest unexpectedly passed with an invalid artifact path" >&2
    exit 1
fi
grep "artifact path invalid" \
    /tmp/kagent-release-manifest-invalid-path.stdout >/dev/null
if grep "Traceback" /tmp/kagent-release-manifest-invalid-path.stderr >/dev/null; then
    echo "release manifest unexpectedly emitted traceback for invalid artifact path" >&2
    exit 1
fi
rm -rf /tmp/kagent-release-manifest-artifact-dir
mkdir -p /tmp/kagent-release-manifest-artifact-dir
printf '{"package":"kagent","version":"0.1.11","artifact_count":"1","artifacts":[{"path":"/tmp/kagent-release-manifest-artifact-dir","sha256":"abc","size_bytes":"123"}]}\n' >/tmp/kagent-release-manifest-directory-path.json
if PYTHONWARNINGS=ignore .venv/bin/kagent-release-manifest \
    --verify /tmp/kagent-release-manifest-directory-path.json \
    >/tmp/kagent-release-manifest-directory-path.stdout \
    2>/tmp/kagent-release-manifest-directory-path.stderr; then
    echo "release manifest unexpectedly passed with a directory artifact path" >&2
    exit 1
fi
grep "artifact is not a file" \
    /tmp/kagent-release-manifest-directory-path.stdout >/dev/null
if grep "Traceback" /tmp/kagent-release-manifest-directory-path.stderr >/dev/null; then
    echo "release manifest unexpectedly emitted traceback for directory artifact path" >&2
    exit 1
fi
rm -rf /tmp/kagent-isolated-wheelhouse
if ! PYTHONWARNINGS=ignore .venv/bin/python -m pip wheel --no-deps . -w /tmp/kagent-isolated-wheelhouse >/tmp/kagent-isolated-wheel-build.log 2>&1; then
    echo "isolated wheel build failed; retrying without build isolation" >&2
    PYTHONWARNINGS=ignore .venv/bin/python -m pip wheel --no-deps --no-build-isolation . -w /tmp/kagent-isolated-wheelhouse >/tmp/kagent-isolated-wheel-build-fallback.log
fi
ls /tmp/kagent-isolated-wheelhouse/kagent-0.1.11-*.whl >/dev/null
rm -rf /tmp/kagent-wheel-install-venv
PYTHONWARNINGS=ignore .venv/bin/python -m venv /tmp/kagent-wheel-install-venv
PYTHONWARNINGS=ignore /tmp/kagent-wheel-install-venv/bin/python -m pip install --no-deps /tmp/kagent-wheelhouse/kagent-0.1.11-*.whl >/tmp/kagent-wheel-install.log
PYTHONWARNINGS=ignore /tmp/kagent-wheel-install-venv/bin/python - <<'PY' >/tmp/kagent-wheel-install-smoke.json
import importlib.metadata
import json

import kagent as package

distribution = importlib.metadata.distribution("kagent")
console_scripts = sorted(
    entry_point.name
    for entry_point in distribution.entry_points
    if entry_point.group == "console_scripts"
)
expected_scripts = [
    "kagent",
    "kagent-metrics",
    "kagent-release-manifest",
    "kagent-trace-prune",
    "kagent-trace-replay",
]
if package.__version__ != "0.1.11":
    raise SystemExit(f"unexpected package version: {package.__version__}")
if console_scripts != expected_scripts:
    raise SystemExit(f"unexpected console scripts: {console_scripts}")
print(
    json.dumps(
        {
            "console_scripts": console_scripts,
            "version": package.__version__,
        },
        sort_keys=True,
    )
)
PY
