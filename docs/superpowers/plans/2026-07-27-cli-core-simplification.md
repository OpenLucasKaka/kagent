# Kagent CLI Core Simplification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reduce Kagent to one Ink interactive CLI backed by one Python LangGraph runtime, while preserving JSONL stdio, one-shot automation, local state, approvals, cancellation, steering, provider setup, trace tools, and npm update/install behavior.

**Architecture:** First extract the small local trace owner from the HTTP package, then delete the complete HTTP/service surface. Next remove Redis/Milvus/Kafka/embedding-memory paths from the retained runtime, delete the duplicate Python terminal, and make the npm launcher route only bare TTY sessions to Ink while forwarding all other invocations unchanged to Python one-shot mode. No compatibility shims or replacement infrastructure are introduced.

**Tech Stack:** Python 3.9+, LangGraph, pytest, Ruff, Node.js, TypeScript, Ink/React, npm packaging, uv lockfile.

---

## File ownership map

**Create**

- `src/kagent/runtime/trace_store.py`: local owner-only trace persistence, pruning, and trace filename safety.
- `tests/test_runtime_trace_store.py`: retained trace persistence/pruning behavior moved out of service tests.

**Delete**

- `src/kagent/service/`, `npm/bin/kagent-serve.js`, `src/kagent/ops/doctor.py`, `src/kagent/ops/release_evidence.py`.
- `Dockerfile`, `.dockerignore`, `deploy/`, service-only examples/scripts/docs/tests listed in Task 2.
- `src/kagent/integrations/`, `src/kagent/providers/embeddings.py`, and their private tests.
- `src/kagent/cli/interactive.py`, `src/kagent/cli/ui.py`.

**Retain explicitly**

- `src/kagent/runtime/presentation.py`: JSONL presentation payloads consumed by Ink.
- `src/kagent/cli/stdio_runtime.py`, `pending_approval.py`, `conversation.py`, `memory.py`, `session_commands.py`.
- `src/kagent/ops/metrics.py`, `release_manifest.py`, `trace_replay.py`.
- `npm/bin/kagent.js`, Ink components/runtime client, npm managed-runtime/update flow, local runtime scripts.
- Historical `docs/superpowers/**`, `docs/iteration_log.md`, and old changelog entries.

### Task 1: Move local trace ownership out of the HTTP package

**Files:**

- Create: `src/kagent/runtime/trace_store.py`
- Create: `tests/test_runtime_trace_store.py`
- Modify: `src/kagent/cli/main.py`
- Modify: `src/kagent/cli/trace.py`
- Modify: `pyproject.toml`
- Modify: `tests/test_cli.py`
- Delete after migration: `tests/test_service_trace_store.py`

- [ ] **Step 1: Add failing runtime-owned trace tests**

Move the persistence, owner-only permission, atomic replacement, path sanitization, age/count pruning, and module-entrypoint cases from `tests/test_service_trace_store.py` into `tests/test_runtime_trace_store.py`. Imports must target:

```python
from kagent.runtime.trace_store import (
    persist_trace,
    prune_runtime_traces,
    prune_traces,
    safe_trace_file_stem,
    trace_path_for_run_id,
)
```

The module-entrypoint test must invoke `python -m kagent.runtime.trace_store`, not the service module. Do not move `runtime_trace_lock` or `load_trace_by_run_id` tests because only HTTP recovery/fleet code consumes them.

- [ ] **Step 2: Run the tests and confirm the ownership seam fails**

Run:

```bash
PYTHONWARNINGS=ignore .venv/bin/python -m pytest \
  tests/test_runtime_trace_store.py tests/test_cli.py tests/test_trace_replay.py -q
```

Expected: collection fails with `ModuleNotFoundError: kagent.runtime.trace_store`.

- [ ] **Step 3: Implement the runtime trace store**

Copy only the retained behavior from `service/trace_store.py` and `service/safety.py`. The public seam must be:

```python
def safe_trace_file_stem(value: object) -> str: ...
def trace_path_for_run_id(run_id: object, trace_dir: str) -> Path: ...
def persist_trace(trace: dict[str, Any], trace_dir: str) -> str: ...
def prune_traces(trace_dir: str, *, max_age_seconds: float, max_count: int) -> dict[str, Any]: ...
def prune_runtime_traces(trace_dir: str, *, max_age_seconds: float, max_count: int) -> dict[str, Any]: ...
def main(argv: Sequence[str] | None = None) -> int: ...
```

Preserve owner-only directory/file modes and temp-file-plus-`os.replace` atomic writes. Update `cli/main.py`, `cli/trace.py`, `tests/test_cli.py`, and `kagent-trace-prune` in `pyproject.toml` to import `kagent.runtime.trace_store`.

- [ ] **Step 4: Verify trace behavior and static quality**

Run:

```bash
PYTHONWARNINGS=ignore .venv/bin/python -m pytest \
  tests/test_runtime_trace_store.py tests/test_cli.py tests/test_trace_replay.py -q
.venv/bin/python -m ruff check \
  src/kagent/runtime/trace_store.py src/kagent/cli/main.py src/kagent/cli/trace.py \
  tests/test_runtime_trace_store.py tests/test_cli.py
```

Expected: all tests pass and Ruff exits 0.

- [ ] **Step 5: Commit the ownership migration**

```bash
git add src/kagent/runtime/trace_store.py src/kagent/cli/main.py src/kagent/cli/trace.py \
  tests/test_runtime_trace_store.py tests/test_cli.py tests/test_service_trace_store.py pyproject.toml
git commit -m "refactor(runtime): own local trace persistence"
```

### Task 2: Delete the HTTP/service product surface

**Files:**

- Delete: `src/kagent/service/`, `npm/bin/kagent-serve.js`, `src/kagent/ops/doctor.py`, `src/kagent/ops/release_evidence.py`
- Delete: `Dockerfile`, `.dockerignore`, `deploy/`, `examples/internal_runtime_client.py`
- Delete: `scripts/smoke_service.sh`, `scripts/smoke_internal_runtime.sh`, `scripts/smoke_real_llm_runtime.sh`, `scripts/staging_acceptance.sh`, `scripts/observability_acceptance.sh`, `scripts/internal_rollout_acceptance.py`, `scripts/production_readiness_audit.py`, `scripts/production_approval_bundle.sh`
- Delete: `docs/deployment.md`, `docs/production-readiness.md`, `docs/internal-rollout.md`
- Delete: all `tests/test_service*.py`, `tests/test_doctor.py`, `tests/test_deployment.py`, `tests/test_examples.py`, `tests/test_internal_rollout_docs.py`, `tests/test_production_readiness_docs.py`, `tests/test_release_evidence.py`
- Modify: `pyproject.toml`, `package.json`, `package-lock.json`, `Makefile`, `scripts/run_checks.sh`
- Modify: `tests/test_packaging.py`, `tests/test_npm_package.py`, `tests/test_makefile.py`, `tests/test_scripts.py`
- Modify: `src/kagent/runtime/tools.py`

- [ ] **Step 1: Change package tests to the reduced public command set**

Make `tests/test_packaging.py` assert the exact remaining Python scripts:

```python
{
    "kagent",
    "kagent-metrics",
    "kagent-release-manifest",
    "kagent-trace-prune",
    "kagent-trace-replay",
}
```

Make `tests/test_npm_package.py` assert the npm `bin` map is exactly `{"kagent": "npm/bin/kagent.js"}` and remove syntax/package expectations for `kagent-serve.js`. Update `tests/test_makefile.py` and `tests/test_scripts.py` to reject service/deployment targets and retain CLI/build/wheel/release-manifest checks.

- [ ] **Step 2: Run package tests and confirm they fail against current metadata**

Run:

```bash
.venv/bin/python -m pytest \
  tests/test_packaging.py tests/test_npm_package.py tests/test_makefile.py tests/test_scripts.py -q
```

Expected: failures mention `kagent-serve`, doctor/release-evidence scripts, or service targets still present.

- [ ] **Step 3: Remove entrypoints and service-only automation**

Remove `kagent-serve`, `kagent-doctor`, and `kagent-release-evidence` from `pyproject.toml`; keep the five scripts above and point `kagent-trace-prune` at `kagent.runtime.trace_store:main`. Reduce `package.json`/`package-lock.json` to one npm bin and remove the `kagent-serve.js` syntax check. Remove service/deployment targets from `Makefile` and service smokes/readiness/evidence blocks from `scripts/run_checks.sh`. Remove the legacy `KAGENT_SERVICE_RUNTIME_WORKSPACE_DIR` fallback in `runtime/tools.py`; retain only `KAGENT_RUNTIME_WORKSPACE_DIR`.

- [ ] **Step 4: Delete the HTTP implementation and private verification surface**

Delete every path listed for Task 2. Do not create compatibility modules under `kagent.service`; Git history is the recovery path.

- [ ] **Step 5: Prove no retained source imports the deleted package**

Run:

```bash
rg -n 'from kagent\.service|import kagent\.service|kagent\.service|kagent-serve|KAGENT_SERVICE_' \
  src tests npm scripts pyproject.toml package.json Makefile \
  --glob '!docs/superpowers/**'
```

Expected: no matches.

- [ ] **Step 6: Verify the retained runtime/package boundary**

Run:

```bash
PYTHONWARNINGS=ignore .venv/bin/python -m pytest \
  tests/test_cli.py tests/test_stdio_runtime.py tests/test_runtime.py \
  tests/test_runtime_tools.py tests/test_runtime_trace_store.py tests/test_trace_replay.py \
  tests/test_packaging.py tests/test_npm_package.py tests/test_makefile.py tests/test_scripts.py -q
npm run build:cli
npm pack --dry-run --json > /tmp/kagent-cli-core-pack.json
```

Expected: tests pass; packed files contain no `kagent-serve.js` or service/deployment asset.

- [ ] **Step 7: Commit the HTTP deletion**

```bash
git add -A
git commit -m "refactor(service): remove HTTP product surface"
```

### Task 3: Remove Redis, Milvus, Kafka, and embedding-memory runtime paths

**Files:**

- Delete: `src/kagent/integrations/`, `src/kagent/providers/embeddings.py`
- Delete: `tests/test_integrations_audit.py`, `tests/test_integrations_backends.py`, `tests/test_integrations_memory.py`, `tests/test_embedding_provider.py`
- Modify: `src/kagent/runtime/tools.py`, `src/kagent/runtime/agent.py`, `src/kagent/runtime/action_graph.py`, `src/kagent/runtime/checkpoint_state.py`, `src/kagent/runtime/policy.py`
- Modify: `src/kagent/cli/session_commands.py`, `tests/test_runtime_tools.py`, `tests/test_runtime.py`

- [ ] **Step 1: Record the removable integration baseline**

Run before deletion:

```bash
.venv/bin/python -m pytest -q \
  tests/test_integrations_backends.py tests/test_integrations_memory.py \
  tests/test_integrations_audit.py tests/test_embedding_provider.py
```

Expected: pass, proving the files being removed are currently coherent.

- [ ] **Step 2: Delete private implementations and tests**

Delete the paths listed above, including `src/kagent/integrations/__init__.py`; do not leave an empty package or add a replacement backend/provider.

- [ ] **Step 3: Shrink the runtime tool registry**

Change `default_runtime_tools` to the retained signature:

```python
def default_runtime_tools(
    *,
    runtime_workspace_dir: str = "",
    runtime_skills_dir: str = "",
    delegate_runner: Callable[[str, int], dict[str, Any]] | None = None,
    include_delegate_tool: bool = True,
) -> dict[str, RuntimeToolSpec]:
```

Remove all Redis/Milvus/embedding env constants/config builders and delete `memory_put`, `memory_get`, `memory_upsert`, `memory_search`, `memory_remember`, `memory_recall`, their schemas, handlers, secret guards, and backend timeout helpers. Compile immediately:

```bash
.venv/bin/python -m py_compile src/kagent/runtime/tools.py
```

Expected: exit 0.

- [ ] **Step 4: Remove external parameters from the runtime graph API**

In `runtime/agent.py`, `action_graph.py`, and `checkpoint_state.py`, remove these fields from every signature, context dictionary, recursive/delegate call, and tool reconstruction:

```text
redis_url
milvus_url
embedding_base_url
embedding_api_key
embedding_model
embedding_timeout_seconds
embedding_max_retries
embedding_retry_backoff_seconds
external_backend_timeout_seconds
```

Delete the system-prompt paragraph advertising the six removed memory tools. Preserve runtime workspace, skills, policy, provider, metadata/tags, hooks, cancellation, steering, checkpointer, and caches.

- [ ] **Step 5: Remove tool policy/catalog exposure and update tests**

Delete the six tool names from `RuntimePolicy.allowed_tools` and remove the `Connected memory` group from `cli/session_commands.py`. Keep local `/memory`, `/compact-memory`, `/clear`, the local workspace `memories` kind, and session JSON state. In `tests/test_runtime_tools.py`, delete backend-private execution tests and memory schemas/assertions; the resulting registry contains 26 tools, with 20 default-allowed and 6 approval-gated. In the checkpoint durability test, replace `embedding_api_key="checkpoint-secret"` with a retained context-only `runtime_workspace_dir=str(tmp_path / "checkpoint-secret")` sentinel.

- [ ] **Step 6: Verify the retained local runtime**

Run:

```bash
rg -n '(redis_url|milvus_url|embedding_(base_url|api_key|model|timeout_seconds|max_retries|retry_backoff_seconds)|external_backend_timeout_seconds|memory_(put|get|upsert|search|remember|recall))' \
  src tests --glob '!docs/superpowers/**'
.venv/bin/python -m pytest -q \
  tests/test_runtime_tools.py tests/test_runtime.py tests/test_runtime_module_boundaries.py \
  tests/test_cli.py tests/test_stdio_runtime.py
```

Expected: search has no executable/test matches and focused tests pass.

- [ ] **Step 7: Commit external integration deletion**

```bash
git add -A
git commit -m "refactor(runtime): remove external memory integrations"
```

### Task 4: Make the Python CLI one-shot and JSONL-only

**Files:**

- Delete: `src/kagent/cli/interactive.py`, `src/kagent/cli/ui.py`
- Modify: `src/kagent/cli/main.py`, `src/kagent/cli/__init__.py`, `src/kagent/cli/provider.py`, `src/kagent/cli/conversation.py`, `src/kagent/cli/commands.py`, `src/kagent/cli/session_commands.py`, `src/kagent/cli/memory.py`
- Modify: `tests/test_cli.py`, `tests/test_stdio_runtime.py`, `tests/test_pending_approval.py`

- [ ] **Step 1: Add failing public CLI behavior tests**

Add subprocess assertions to `tests/test_cli.py`:

```python
def test_cli_rejects_removed_classic_flag():
    result = run_cli("--classic")
    assert result.returncode == 2
    assert "unrecognized arguments: --classic" in result.stderr
    assert "Traceback" not in result.stderr

def test_cli_requires_goal_when_no_inspection_command_is_used():
    result = run_cli()
    assert result.returncode == 2
    assert "goal is required unless --list-tools, --graph, --version, or --configure is used" in result.stderr

def test_cli_help_has_no_python_interactive_options():
    result = run_cli("--help")
    assert result.returncode == 0
    assert "--interactive" not in result.stdout
    assert "--interactive-json" not in result.stdout
    assert "--session-memory" not in result.stdout
    assert "--classic" not in result.stdout
```

Use the existing subprocess helper name/signature in the file rather than introducing a duplicate helper. Preserve the deterministic one-shot `--runtime-plan` test.

- [ ] **Step 2: Run the CLI tests and confirm old interactive behavior conflicts**

Run:

```bash
.venv/bin/python -m pytest tests/test_cli.py -q
```

Expected: new no-goal/help assertions fail while the classic interactive parser/loop remains.

- [ ] **Step 3: Remove Python interactive parsing and dispatch**

In `cli/main.py`, remove `--interactive`, `--interactive-json`, `--session-memory`, `_session_memory_path_from_args`, imports from `cli.interactive`/`cli.ui`, and the entire interactive execution branch. With no goal and no `--list-tools`, `--graph`, `--version`, or `--configure`, call `parser.error` with the tested message. Preserve one-shot runtime plans, output/trace options, provider setup for explicit goals, metadata/tags, and failure exit codes. Export only `main` from `cli/__init__.py`.

- [ ] **Step 4: Relocate the two retained helper responsibilities**

Move `runtime_setup_message()` and `runtime_ui_color_enabled()` from `cli/ui.py` into `cli/provider.py` without changing their observed output. Move only bounded non-empty output joining/summarization needed by `_runtime_memory_answer_from_observations` into private helpers in `cli/conversation.py`. Do not migrate terminal step/progress/status/approval rendering.

- [ ] **Step 5: Narrow commands to the JSONL-executable catalog**

Replace `RuntimeInteractiveCommand`/`runtime_interactive_commands()` with `SessionCommand`/`runtime_session_commands()` and expose exactly:

```text
/help
/pwd
/cd PATH
/status
/memory
/compact-memory
/clear
/reset
/config
/tools
```

Keep existing supported aliases. Remove classic-only `/last`, `/compact`, `/json`, `/trace`, `/save-trace`, `/doctor`, and `exit`. Make `session_commands.py` use this catalog directly instead of maintaining a second `_SUPPORTED_COMMANDS` filter. Update `tests/test_stdio_runtime.py` to assert the exact ready-event command catalog and absence of removed commands.

- [ ] **Step 6: Remove prompt-toolkit history integration and delete classic modules**

Delete `runtime_prompt_history()` from `cli/memory.py`; retain `default_runtime_history_path()`, secure path preparation, and `clear_runtime_history()` because JSONL `/reset` clears compatible existing state. Delete `cli/interactive.py` and `cli/ui.py`. Delete classic renderer/loop tests from `tests/test_cli.py` instead of porting them; retain memory primitives, provider configuration, one-shot, trace snapshot, introspection, and invalid-option coverage.

- [ ] **Step 7: Verify Python runtime seams**

Run:

```bash
.venv/bin/python -m pytest \
  tests/test_cli.py tests/test_stdio_runtime.py tests/test_pending_approval.py -q
rg -n 'cli\.interactive|cli\.ui|_run_runtime_interactive|RuntimeInteractive|runtime_interactive_|prompt_toolkit' \
  src tests --glob '!docs/superpowers/**'
```

Expected: tests pass and search returns no source/test matches.

- [ ] **Step 8: Commit the Python terminal deletion**

```bash
git add -A
git commit -m "refactor(cli): remove Python interactive terminal"
```

### Task 5: Make Ink the only interactive launcher and remove prompt_toolkit

**Files:**

- Modify: `npm/src/launcher.ts`, `npm/src/ink-runner.tsx`, `npm/bin/kagent.js`
- Modify: `npm/src/launcher.test.ts`, `npm/src/ink-runner.test.ts`
- Regenerate: `npm/lib/launcher.js`, `npm/lib/ink-runner.js`, corresponding tests/maps if emitted by the repository build
- Modify: `pyproject.toml`, `uv.lock`, `scripts/run_checks.sh`, `tests/test_scripts.py`, `tests/test_npm_package.py`

- [ ] **Step 1: Write failing launcher routing tests**

Cover these exact rules in `launcher.test.ts`:

```text
bare args + TTY               -> Ink
any args, including --classic -> Python unchanged
bare args + non-TTY           -> Python unchanged
KAGENT_CLASSIC_UI=1           -> still Ink for bare TTY
Ink startup failure           -> concise rejection, never Python fallback
```

The failure assertion must contain `kagent: terminal UI unavailable: react missing`, and the recorded dependency events must contain no Python invocation.

- [ ] **Step 2: Run the Node tests and confirm fallback behavior fails them**

Run:

```bash
npm run build:cli
node --test npm/lib/launcher.test.js npm/lib/ink-runner.test.js
```

Expected: failure because `--classic` is stripped or Ink failures still enter Python.

- [ ] **Step 3: Simplify launcher selection**

Implement these predicates without an environment override:

```typescript
export function shouldRunInk(args: string[], stdin: NodeJS.ReadStream): boolean {
  return args.length === 0 && Boolean(stdin.isTTY);
}

export function shouldRunAutomaticCheck(
  args: string[],
  env: NodeJS.ProcessEnv,
  stdin: NodeJS.ReadStream,
): boolean {
  return args.length === 0 && Boolean(stdin.isTTY) && !env.KAGENT_NO_SELF_UPDATE;
}
```

Delete `classicArgs`, `KAGENT_CLASSIC_UI`, fallback callback/options, and all `--classic` routing. Bare TTY calls Ink once; every other invocation calls Python once with the original `args` array.

- [ ] **Step 4: Make Ink startup failure concise**

In `ink-runner.tsx`, wrap dynamic import/render startup failures as `new Error("kagent: terminal UI unavailable: " + errorMessage(error))` with no fallback callback. Ensure `npm/bin/kagent.js` catches the rejected launch promise, writes one error line without a stack, and sets exit code 1.

- [ ] **Step 5: Remove the Python terminal dependency and stale checks**

Delete `prompt_toolkit>=3.0,<4` from `pyproject.toml`, regenerate `uv.lock` with `uv lock`, and verify `prompt-toolkit` is absent. In `scripts/run_checks.sh`, remove classic interactive pipe/import smokes; retain deterministic one-shot and JSONL stdio coverage. Update `tests/test_scripts.py`/`tests/test_npm_package.py` to assert Ink + stdio + one-shot remain and classic/prompt-toolkit text is absent.

- [ ] **Step 6: Regenerate and verify the launcher**

Run:

```bash
uv lock
npm run build:cli
node --test npm/lib/launcher.test.js npm/lib/ink-runner.test.js
.venv/bin/python -m pytest tests/test_scripts.py tests/test_npm_package.py tests/test_packaging.py -q
rg -n 'KAGENT_CLASSIC_UI|classicArgs|using classic CLI|fallback:|prompt_toolkit|prompt-toolkit' \
  src npm scripts tests pyproject.toml uv.lock --glob '!docs/superpowers/**'
```

Expected: tests pass and invariant search has no executable/package matches.

- [ ] **Step 7: Commit the Ink-only launcher**

```bash
git add -A
git commit -m "refactor(cli): make Ink the only interactive UI"
```

### Task 6: Rewrite the current product documentation around the CLI core

**Files:**

- Modify: `README.md`, `docs/architecture.md`, `docs/operations.md`, `SECURITY.md`, `CHANGELOG.md`
- Modify: `tests/test_docs.py`, `tests/test_operations_docs.py`, `tests/test_security_docs.py`
- Preserve as history: `docs/superpowers/**`, prior changelog releases, `docs/iteration_log.md`

- [ ] **Step 1: Change documentation tests to the confirmed product boundary**

Current documentation tests must positively assert:

```text
bare kagent opens Ink on a TTY
kagent "goal" is the non-interactive automation path
Ink talks to kagent.cli.stdio_runtime over JSONL
local trace prune/replay and release manifest commands remain
local session/provider/workspace state remains
```

They must negatively assert current public docs contain none of:

```text
kagent-serve
/openapi.json
KAGENT_SERVICE_
Redis / Milvus / Kafka setup
--classic
Python interactive fallback
--interactive-json
--session-memory as a public CLI flag
prompt_toolkit terminal history
```

Exclude historical `docs/superpowers/**` and old changelog sections from negative scans.

- [ ] **Step 2: Run doc tests and confirm the old product claims fail**

Run:

```bash
.venv/bin/python -m pytest \
  tests/test_docs.py tests/test_operations_docs.py tests/test_security_docs.py -q
```

Expected: failures point at service deployment, external backend, or classic terminal guidance.

- [ ] **Step 3: Rewrite README and architecture**

Document only the two real paths:

```text
interactive: npm launcher -> Ink -> JSONL stdio -> Python runtime -> local tools/state
automation:  npm launcher -> Python one-shot CLI -> Python runtime -> local tools/state
```

Remove Service/API/auth/rate-limit/idempotency/fleet/recovery/doctor/deployment sections and classic fallback/options. Preserve provider setup, approvals, cancel/steer, local session memory, local tools, trace replay/pruning, npm update channels, release manifest, and `runtime/presentation.py` as the Ink presentation boundary.

- [ ] **Step 4: Rewrite operations and security guidance**

Keep daily local checks, continuous iteration, local metrics summaries, artifact capture, unified Kagent home, npm managed runtime/update flow, one-shot/Ink operation, trace prune/replay, release manifest verification, local workspace approvals, bounded shell/network tools, provider-secret redaction, owner-only state/trace files, path/symlink protection, and managed-runtime integrity. Remove HTTP bearer auth, request framing, endpoint diagnostics, rate limiting, service env vars, Docker/Kubernetes/Prometheus/Grafana rollout, readiness, and production approval material.

- [ ] **Step 5: Record the intentional breaking removal**

Add an Unreleased `Removed` entry to `CHANGELOG.md` for `kagent-serve`, HTTP/deployment assets, Redis/Milvus/Kafka/embedding-memory tools, Python classic UI/options, and `prompt_toolkit`. Do not rewrite old release history.

- [ ] **Step 6: Verify current public documentation**

Run:

```bash
.venv/bin/python -m pytest \
  tests/test_docs.py tests/test_operations_docs.py tests/test_security_docs.py -q
rg -n -i '(kagent-serve|/openapi\.json|KAGENT_SERVICE_|KAGENT_(REDIS|MILVUS|KAFKA|EMBEDDING)|--classic|classic Python|classic terminal|--interactive-json|--session-memory|prompt_toolkit)' \
  README.md docs/architecture.md docs/operations.md SECURITY.md \
  --glob '!docs/superpowers/**'
```

Expected: tests pass and the scan returns no obsolete current-product guidance.

- [ ] **Step 7: Commit the documentation cleanup**

```bash
git add README.md docs/architecture.md docs/operations.md SECURITY.md CHANGELOG.md \
  tests/test_docs.py tests/test_operations_docs.py tests/test_security_docs.py
git commit -m "docs: describe the CLI-only product"
```

### Task 7: Run full verification and measure the simplification

**Files:**

- Verify: entire repository
- Modify only if a retained test exposes a regression caused by Tasks 1-6; do not broaden scope into the follow-up runtime refactor.

- [ ] **Step 1: Run invariant scans**

```bash
rg -n 'from kagent\.service|import kagent\.service|kagent\.service|kagent-serve|KAGENT_SERVICE_' \
  src tests npm scripts pyproject.toml package.json Makefile --glob '!docs/superpowers/**'
rg -n -i '(KAGENT_(REDIS|MILVUS|KAFKA|EMBEDDING)|KAGENT_EXTERNAL_BACKEND_TIMEOUT_SECONDS|memory_(put|get|upsert|search|remember|recall))' \
  src tests npm scripts README.md SECURITY.md docs --glob '!docs/superpowers/**'
rg -n 'prompt_toolkit|KAGENT_CLASSIC_UI|_run_runtime_interactive|run_runtime_interactive|classicArgs|using classic CLI' \
  src npm scripts tests pyproject.toml uv.lock README.md docs --glob '!docs/superpowers/**'
```

Expected: zero current source/test/package/public-doc matches. Local session memory and the local workspace kind `memories` are valid and must not be removed.

- [ ] **Step 2: Run Python static checks**

```bash
.venv/bin/python -m ruff check src tests
.venv/bin/python -m compileall -q src
```

Expected: exit 0.

- [ ] **Step 3: Run Node/Ink checks**

```bash
npm run build:cli
npm run check
```

Expected: TypeScript builds; Node/Ink tests and syntax checks pass.

- [ ] **Step 4: Run the complete Python suite**

```bash
PYTHONWARNINGS=ignore .venv/bin/python -m pytest -q
```

Expected: all retained tests pass with HTTP/integration/classic-only tests deleted.

- [ ] **Step 5: Run deterministic behavior smokes**

```bash
.venv/bin/python -m kagent.cli \
  "capture hello" \
  --runtime-plan '{"actions":[],"final_answer":"captured hello"}'
.venv/bin/python -m kagent.cli --classic
.venv/bin/python -m kagent.cli --help
printf '%s\n' \
  '{"type":"run_request","goal":"capture hello","runtime_plan":"{\"actions\":[],\"final_answer\":\"captured hello\"}"}' \
  | .venv/bin/python -m kagent.cli.stdio_runtime
node npm/bin/kagent.js --version
npm pack --dry-run --json > /tmp/kagent-cli-core-final-pack.json
```

Expected: one-shot returns `status=done`; `--classic` exits 2 as unknown with no traceback; help lacks removed options; JSONL emits `runtime_ready`, lifecycle events, and a terminal event; npm version succeeds; the pack contains Ink/JSONL/one-shot code and no deleted surface.

- [ ] **Step 6: Measure source reduction and inspect final diff**

```bash
git diff --stat b743d1f..HEAD
git diff --check b743d1f..HEAD
find src tests npm scripts docs -type f \( -name '*.py' -o -name '*.ts' -o -name '*.tsx' -o -name '*.js' \) -print0 \
  | xargs -0 wc -l | tail -n 1
git status --short
```

Expected: materially negative line count, no whitespace errors, and only the pre-existing user-owned untracked `docs/superpowers/plans/2026-07-13-npm-update-channels.md` remains outside committed work.

- [ ] **Step 7: Final review and commit any verification-only corrections**

If verification required scoped corrections, commit them atomically:

```bash
git add -A
git commit -m "test: verify CLI core simplification"
```

If no corrections were needed, do not create an empty commit.

## Self-review

- Spec coverage: HTTP/service, deployment/operations, external infrastructure, embedding-memory tools, classic Python UI, launcher fallback, dependencies, docs, scripts, packaging, and retained CLI behaviors each map to a task.
- Dependency order: trace ownership moves before service deletion; service deletion precedes integration cleanup; runtime/API cleanup precedes classic UI deletion; launcher/dependency cleanup precedes final docs and full verification.
- Type consistency: `default_runtime_tools` has one retained signature; command naming is consistently `SessionCommand`/`runtime_session_commands`; trace imports consistently target `kagent.runtime.trace_store`.
- No placeholders or compatibility shims are planned. The follow-up deep runtime refactor remains explicitly out of scope until this deletion phase is green.
