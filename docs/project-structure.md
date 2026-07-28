# Project structure

This is the maintainer map for the current CLI-only codebase. It describes
where behavior lives, which Interfaces connect Modules, and the direction in
which calls should flow. `docs/architecture.md` explains runtime behavior in
more depth; this document answers “where should I read or change code?”

## Execution paths

The product has two entry paths and one shared Python runtime.

```text
bare kagent + TTY
  npm/bin/kagent.js
  -> npm/src/launcher.ts
  -> npm/src/ink-runner.tsx
  -> npm/src/App.tsx
  -> npm/src/runtime-client.ts
  -> python -m kagent.cli.stdio_runtime
  -> src/kagent/cli/stdio_runtime.py
  -> src/kagent/runtime/agent.py

kagent "goal" or discovery/config arguments
  npm/bin/kagent.js
  -> npm/src/launcher.ts
  -> managed Python entrypoint
  -> src/kagent/cli/main.py
  -> src/kagent/runtime/agent.py
```

The JSONL protocol is the cross-language Seam. Ink is its terminal Adapter;
`StdioRuntimeSession` is its Python Adapter. Both paths end at the
`run_runtime_agent` Interface and use the same LangGraph, policy, tools, and
workspace rules.

## Top-level layout

```text
Kagent/
├── npm/                 Node/TypeScript launcher and Ink terminal
├── src/kagent/          Python package and LangGraph runtime
├── tests/               Python behavior and boundary tests
├── scripts/             local verification and iteration commands
├── docs/                current architecture and operation guides
├── package.json         npm package, scripts, and shipped file allowlist
├── pyproject.toml       Python package, dependencies, and console scripts
└── tsconfig.json        TypeScript build configuration
```

Most of `npm/lib/` is compiled output. The deliberate exception is
`npm/lib/python-runner.js`, the authored low-level managed-runtime Module used
before the TypeScript bundle can start Python. Caches, virtual environments,
and egg metadata are also Implementation output, not source boundaries.

## Node and Ink Modules

`npm/src/launcher.ts` is the public routing Module. It handles update commands,
selects Ink only for a bare TTY invocation, and otherwise delegates to the
managed Python runner. It should not contain UI state or runtime logic.

`npm/src/ink-runner.tsx` is the small Ink bootstrap Adapter.
`npm/src/App.tsx` owns interactive state: input, transcript, approvals,
cancellation, steering, provider setup, commands, and rendering. Supporting UI
Modules keep local concerns next to it:

- `npm/src/app-state.ts`, `npm/src/activity.ts`, and
  `npm/src/transcript.ts` hold terminal-facing state projections.
- `npm/src/editor.ts`, `npm/src/terminal-input.ts`,
  `npm/src/terminal-text.ts`, and `npm/src/terminal-width.ts` handle input and
  terminal constraints.
- `npm/src/ui-components.tsx`, `npm/src/provider-setup.ts`,
  `npm/src/commands.ts`, and `npm/src/approval-choice.ts` provide focused UI
  behavior.

`npm/src/runtime-client.ts` owns the JSONL child lifecycle. Its Interface sends
protocol requests and delivers protocol events; it must not interpret Python
tool internals. `npm/src/protocol.ts` contains the shared TypeScript protocol
types.

The managed-runtime and release Modules sit below the launcher:

- `npm/lib/python-runner.js` locates Python, prepares immutable cached
  environments, and starts Python entrypoints or Modules.
- `npm/src/kagent-home.ts` resolves user-level state and cache paths.
- `npm/src/update-manager.ts` maps release channels to npm distribution tags
  and performs checked upgrades.

This direction keeps the terminal Adapter replaceable without coupling the
runtime to React or Ink.

## Python Modules

### Package Interface

`src/kagent/__init__.py` is the small public Python Interface. It lazily exposes
the runtime entrypoint, topology, and provider types so version inspection does
not load the full Implementation.

### CLI Adapters

`src/kagent/cli/main.py` owns one-shot argument parsing, discovery commands,
provider configuration, runtime invocation, JSON output, and exit status.

`src/kagent/cli/stdio_runtime.py` owns the long-lived JSONL session lifecycle.
It coordinates active runs, approvals, cancellation, steering, memory,
provider changes, and session commands. Its neighboring Modules keep state
rules local:

- `src/kagent/cli/memory.py` and `src/kagent/cli/conversation.py` manage bounded,
  redacted session context.
- `src/kagent/cli/pending_approval.py` persists resumable approval state.
- `src/kagent/cli/commands.py` and `src/kagent/cli/session_commands.py` define
  and execute the advertised command catalog.
- `src/kagent/cli/provider.py` and `src/kagent/cli/trace.py` adapt provider and
  trace errors for CLI users.

CLI Modules may call runtime, provider, and utility Modules. Runtime Modules
must not import the CLI layer.

### Runtime core

`src/kagent/runtime/agent.py` owns graph construction, planning, bounded
iteration, replanning, progress, and final result assembly. Its high-Leverage
Interface is `run_runtime_agent`.

The runtime is split at durable or policy-sensitive Seams:

- `src/kagent/runtime/action_graph.py` prepares and executes graph actions.
- `src/kagent/runtime/checkpoint_state.py` owns checkpoint-safe graph contracts.
- `src/kagent/runtime/types.py` validates plans, actions, and observations.
- `src/kagent/runtime/policy.py` decides whether an effect is direct, rejected,
  or approval-gated.
- `src/kagent/runtime/tools.py` keeps tool schemas, validation, policy dispatch,
  and handlers behind one registry Interface.
- `src/kagent/runtime/presentation.py` projects bounded, redacted activity for
  Ink without leaking raw tool inputs.
- `src/kagent/runtime/cancellation.py` and
  `src/kagent/runtime/steering.py` provide thread-safe control at runtime safe
  points.

Filesystem and durable-state Adapters are isolated in
`src/kagent/runtime/workspace.py`, `src/kagent/runtime/file_transaction.py`,
`src/kagent/runtime/checkpoint_storage.py`,
`src/kagent/runtime/patch_checkpoints.py`,
`src/kagent/runtime/trace_store.py`, and `src/kagent/runtime/sandbox.py`.
Keeping their invariants local gives the runtime Depth without spreading path,
atomic-write, rollback, and OS rules across tool handlers.

### Providers, operations, and utilities

`src/kagent/providers/llm.py` is the provider Adapter boundary. It owns source
precedence, private config persistence, OpenAI-compatible requests, redacted
errors, and deterministic fake providers. The runtime receives a provider
object and does not select vendors itself.

`src/kagent/ops/metrics.py`, `src/kagent/ops/release_manifest.py`, and
`src/kagent/ops/trace_replay.py` are leaf command Modules. They may read runtime
artifacts; the runtime must not depend on them.

`src/kagent/utils/paths.py` centralizes user-level path resolution and migration.
`src/kagent/utils/json_output.py` centralizes JSON-safe output. Utilities should
remain small and earn reuse from multiple production callers.

## State and workspace boundaries

User-level state defaults below `~/.kagent` and can be relocated with
`KAGENT_HOME`:

```text
~/.kagent/config/provider.json
~/.kagent/state/sessions/<session-id>.json
~/.kagent/state/pending-approvals/<session-id>.json
~/.kagent/state/patches/
~/.kagent/cache/npm-python/
~/.kagent/cache/npm-self-update.json
```

The active project boundary is separate: `$PWD/.kagent` belongs to runtime
workspace assets and project skills. Code that changes either boundary should
go through the existing path, workspace, or checkpoint Adapter instead of
opening files directly from orchestration code.

## Tests and release entrypoints

Python tests live in `tests/` and follow public behavior or Module boundaries.
Ink and launcher tests live next to their TypeScript source as
`npm/src/*.test.ts` or `npm/src/*.test.tsx` and compile into `npm/lib/`.

Use `scripts/run_checks.sh` for the complete local gate. The underlying checks
are Python pytest and Ruff, TypeScript compilation and Node tests, CLI smoke
checks, and package-content verification. `scripts/continuous_iterate.sh`
repeats the same gate for local iteration. `scripts/smoke_apply_patch_runtime.sh`
exercises the approval-gated patch workflow.

The npm publish allowlist is defined by `package.json`; Python console scripts
and runtime dependencies are defined by `pyproject.toml`. A release must build
`npm/lib/`, pass the complete gate, inspect `npm pack --dry-run`, and only then
publish the already-versioned package.

## Finding the right change location

Start from the closest public Interface and follow calls inward:

- Terminal rendering or key behavior: `npm/src/App.tsx` and its focused UI
  Modules.
- Child startup, protocol transport, or restart: `npm/src/runtime-client.ts`.
- Bare-TTY versus argument routing or updates: `npm/src/launcher.ts`.
- One-shot flags and JSON output: `src/kagent/cli/main.py`.
- Interactive session lifecycle: `src/kagent/cli/stdio_runtime.py`.
- Planning, iteration, or final results: `src/kagent/runtime/agent.py`.
- Tool schema, authorization, or execution: `src/kagent/runtime/tools.py` and
  `src/kagent/runtime/policy.py`.
- Files, patches, traces, or shell confinement: the matching runtime Adapter.
- Provider selection or requests: `src/kagent/providers/llm.py`.

Prefer a direct change at that ownership point. Avoid pass-through helpers,
duplicate validation, and parallel call paths that weaken Locality.

## Deepening candidates

Future refactoring should preserve current Interfaces and be driven by a real
change need, not file length alone. The strongest candidates are improving
orchestration Locality inside `src/kagent/runtime/agent.py`, grouping private
tool-domain Implementation inside `src/kagent/runtime/tools.py` without
expanding its registry Interface, and tightening session-lifecycle Locality in
`src/kagent/cli/stdio_runtime.py`. Moving the authored
`npm/lib/python-runner.js` behind a typed source boundary is also worthwhile,
but it should be its own tested migration because it controls runtime
installation and secure filesystem operations. Each change should reduce
caller knowledge or make an existing Seam deeper; it should not add another
public layer.

The CLI-only boundary is deliberate. New work should deepen the two supported
paths instead of creating another runtime, transport, or interactive stack.
