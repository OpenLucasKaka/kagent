# Project structure

Kagent is a CLI product with one interactive UI and one runtime: Ink renders the
terminal, while Python and LangGraph execute every agent run. Generated files in
`npm/lib/` are build output; authored Node code lives in `npm/src/`.

## Read the main path

For an interactive invocation, read these files in order:

```text
npm/bin/kagent.js
-> npm/src/launcher.ts
-> npm/src/ink-runner.tsx
-> npm/src/App.tsx
-> npm/src/runtime-client.ts
-> src/kagent/cli/stdio_runtime.py
-> src/kagent/cli/runtime_session.py
-> src/kagent/runtime/agent.py
-> src/kagent/runtime/run_coordinator.py
-> src/kagent/runtime/action_graph.py
-> src/kagent/runtime/tools.py
-> src/kagent/runtime/_tools/<domain>.py
```

Each arrow crosses one named interface. Calls move inward; Python runtime code
never imports the CLI or Ink layers, and normal callers never import a private
`_tools` or `_llm` module.

With arguments, `launcher.ts` invokes the managed Python `kagent` entrypoint and
`src/kagent/cli/main.py` handles the one-shot request. Both CLI paths end at
`run_runtime_agent` and share the same graph, policy, tools, and state rules.

## Top-level layout

```text
Kagent/
├── npm/                 TypeScript launcher and Ink terminal UI
├── src/kagent/          Python CLI, LangGraph runtime, providers, and utilities
├── tests/               Python behavior and ownership tests
├── scripts/             complete checks and focused smoke flows
├── docs/                maintainer maps and operational notes
├── package.json         npm scripts and publish allowlist
├── pyproject.toml       Python package and console entrypoints
└── tsconfig.json        TypeScript build configuration
```

## Node and Ink ownership

- `launcher.ts` selects update commands, bare-TTY Ink, or the Python entrypoint.
- `python-runner.ts` is the typed source for managed Python installation and
  process spawning. `npm/lib/python-runner.js` is generated from it.
- `ink-runner.tsx` binds React/Ink and mounts the application.
- `App.tsx` owns React hooks, subscriptions, timers, effect execution, and view
  assembly. It does not implement key transitions or protocol framing.
- `interaction.ts` is the pure input/mode state machine. It returns typed effects
  such as run, steer, cancel, approval, configure, command, and exit.
- `terminal-layout.ts` owns terminal geometry, row budgets, wrapping, cursor, and
  IME-safe calculations. `ink-views.tsx` owns bound rendering only.
- `runtime-client.ts` is the only Node module that owns the Python child and
  JSONL lifecycle. `protocol.ts` defines requests and events.
- `app-state.ts`, `editor.ts`, `terminal-input.ts`, `transcript.ts`,
  `provider-setup.ts`, and `commands.ts` each own their named state projection.

## Python CLI ownership

- `cli/main.py` handles one-shot flags, discovery, JSON output, and exit status.
- `cli/stdio_runtime.py` is a small JSONL transport: parse, emit, and preserve
  immediate cancel/steer delivery.
- `cli/runtime_session.py` owns the long-lived session lifecycle: active worker,
  approval recovery, provider changes, memory, commands, and completion events.
- `cli/memory.py`, `conversation.py`, and `pending_approval.py` own their durable
  session state. Default user paths go through `utils/paths.py`.

The transport may call the session. The session may call runtime/provider
facades. Runtime modules do not import the CLI package.

## Runtime ownership

- `runtime/agent.py` defines LangGraph topology and exposes `run_runtime_agent`.
- `runtime/run_coordinator.py` owns one run's mutable plan-act-observe-replan
  lifecycle, control boundaries, hooks, progress, and final result.
- `runtime/action_graph.py` owns the checkpointed fast path for one directly
  allowed action.
- `runtime/checkpoint_state.py` owns checkpoint-safe graph contracts and the
  in-process `CheckpointHandoff` that prevents sensitive data persistence and
  uncertain side-effect replay.
- `runtime/plan.py` owns plan/action/observation types, strict parsing,
  dependencies, materialization, and JSON Pointer resolution.
- `runtime/policy.py` decides whether an action is allowed, rejected, or requires
  approval. Tool execution happens only after this gate.
- `runtime/tools.py` is the stable registry facade. Private implementation is
  grouped under `runtime/_tools/`:
  - `contract.py`: tool spec, schema validation, timeout/error observations.
  - `files.py`: read/list files and checkpointed patch/revert.
  - `workspace.py`: versioned virtual workspace operations.
  - `effects.py`: shell, HTTP, URL, and macOS application effects.
  - `structured.py`: notes, artifacts, matrices, text, rubrics, and task state.
  - `skills.py`: skill discovery and bounded delegation.
- `runtime/patch_checkpoints.py` owns signed patch storage and revert semantics;
  `file_transaction.py` separately owns multi-file commit and rollback.

Supporting modules such as `workspace.py`, `sandbox.py`, `presentation.py`,
`cancellation.py`, `steering.py`, `hooks.py`, and `trace_store.py` remain deep
owners of one invariant rather than pass-through layers.

## Provider and user-state ownership

`providers/llm.py` is the stable provider facade and retains deterministic fake
providers for tests. Private implementation is split into:

- `providers/_llm/config.py`: provider kinds, precedence, validation, setup
  metadata, and owner-only persistence.
- `providers/_llm/openai_compatible.py`: HTTP transport, streaming, retries,
  diagnostics, and redacted failures.

`utils/paths.py` owns `~/.kagent` resolution, legacy migration, and final
config/state child paths. Callers with explicit overrides bypass default-path
migration; callers using defaults do not sequence migration themselves.

```text
~/.kagent/config/provider.json
~/.kagent/state/sessions/<session-id>.json
~/.kagent/state/pending-approvals/<session-id>.json
~/.kagent/state/patches/
~/.kagent/cache/npm-python/
~/.kagent/cache/npm-self-update.json
```

Project-local runtime assets remain under `$PWD/.kagent` and are separate from
user-level configuration and state.

## Tests and delivery

Node behavior tests live beside `npm/src/*.test.ts` and `npm/src/*.test.tsx`.
Python tests follow public behavior or enforce module direction. Tool tests
mirror the five private domains while importing only `kagent.runtime.tools`.

Run `scripts/run_checks.sh` for the complete gate. A release must also run
`npm pack --dry-run`, inspect the allowlist, and confirm the build generated no
uncommitted source change. The package contains the bin, compiled `npm/lib`, the
Python package, README, and metadata; it excludes TypeScript source, tests,
caches, secrets, and alternate CLI/runtime stacks.

When changing code, start at the closest public interface above and move inward.
Prefer deleting a pass-through helper over adding another call layer; preserve
the JSONL protocol, approval/cancellation semantics, and facade imports.
