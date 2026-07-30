# Architecture

kagent has two public execution paths. Both terminate in the same bounded
Python LangGraph runtime and the same local tool registry; they differ only in
the client boundary and output lifecycle.

```text
bare kagent + TTY -> npm launcher -> Ink -> JSONL -> kagent.cli.stdio_runtime -> LangGraph + local tools
kagent "goal"     -> npm launcher -> kagent.cli.main -> LangGraph + local tools -> JSON result
```

There is no third interactive runtime. In particular, an Ink startup failure is
terminal and has no Python interactive fallback.

## Interactive TTY path

The npm launcher selects Ink only when the argument list is empty and stdin is
a TTY. `npm/src/App.tsx` owns terminal input, the transcript, approvals,
cancellation, steering, provider setup, and rendering. `npm/src/runtime-client.ts`
spawns `python -m kagent.cli.stdio_runtime` in the active working directory and
keeps that child for the Ink session.

`src/kagent/cli/stdio_runtime.py` is the Ink adapter. It accepts JSONL requests,
holds the current session state, invokes `run_runtime_agent`, and emits JSONL
events. Each line is one JSON object and stdout is reserved for protocol data.
The request types are:

- `run_request`: goal, optional `max_iterations`, and optional test
  `runtime_plan`;
- `approval_response`: action ID plus an approve or reject boolean;
- `cancel_request`: cooperative cancellation with an optional reason;
- `steer_request`: latest-wins guidance for the active run;
- `provider_configure`: provider, endpoint, model, and secret credential;
- `session_command`: one command from the runtime-advertised local catalog.

The principal events are `runtime_ready`, `runtime_unavailable`, `run_started`,
`run_progress`, `approval_required`, `run_cancel_requested`,
`run_steer_queued`, `run_steer_rejected`, `run_completed`, `run_failed`, and the
provider or session-command completion events. `runtime_ready` contains a
redacted provider snapshot, provider choices, the executable command catalog,
and any pending-approval lifecycle marker.

By default, the client generates fresh owner-only session-memory and
pending-approval paths and writes them into the child environment. Explicit
`KAGENT_SESSION_MEMORY_PATH` and `KAGENT_PENDING_APPROVAL_PATH` values can reuse
paths across launches or be managed by an embedding client. A child restart in
the active Ink client retains the active paths, including any unexecuted
approval state.

## One-shot automation path

Any non-update argument bypasses Ink and calls the Python `kagent` entry point.
`src/kagent/cli/main.py` owns one-shot, introspection, and provider configuration
behavior. A positional goal produces one complete JSON runtime result;
`--version`, `--list-tools`, and `--graph` produce discovery JSON; and
`--configure` writes local provider configuration.

The one-shot path supports bounded iterations, non-secret tags and metadata,
deterministic `runtime_plan` input for tests, optional trace persistence, an
additional JSON output file, and automation-friendly failed-run exit status.
It has no interactive session loop.

## LangGraph runtime

`src/kagent/runtime/agent.py` owns the shared graph:

```text
prepare -> planner -> prepare_action -> mark_action_executing
                                      -> execute_action -> runtime_loop -> finalize
```

The planner must emit a strict action plan. Action IDs are unique correlation
handles for dependencies, observations, approval, and replay. Inputs are
validated against tool schemas before execution. The loop is bounded by
`max_iterations`, applies cooperative cancellation at safe boundaries, consumes
at most the latest queued steering instruction, and can replan after a failed
observation when budget remains.

Policy separates direct local computation from risky effects. Workspace
changes, bounded shell commands, outbound fetches, URL opening, and application
opening can require explicit approval. Approval resumes only the named pending
action and preserves the remaining plan; rejection completes the request
without performing it.

## Runtime and presentation payloads

The Python result and trace retain runtime data: plan, observations, events,
progress events, iteration counts, status, errors, artifacts, steps, timing,
and approval state. This data supports one-shot JSON, trace replay, metrics, and
local debugging.

`src/kagent/runtime/presentation.py` is a separate projection boundary.
`runtime/presentation` data is attached to selected `run_progress` events so
Ink can render safe activity without interpreting arbitrary tool output. A
presentation may contain:

```json
{
  "title": "Updated files",
  "detail": "2 files: README.md, docs/architecture.md",
  "content": "optional bounded content",
  "truncated": false
}
```

The projector redacts secret-like text, bounds visible content, and emits
nothing when a tool result cannot be represented safely. Tool input and the
full observation remain on the runtime side of the JSONL boundary.

## Local tools and workspace

`src/kagent/runtime/tools.py` registers schema-checked tools for structured
artifacts, decisions, tasks, workspace files, versioned runtime assets, local
applications, approved outbound requests, approved shell commands, skills, and
bounded delegation. The active project boundary is derived from the current
working directory; file operations validate paths and reject traversal or
unsafe symlinks.

Shell execution has bounded time and output, a minimal environment, workspace
confinement, and an OS-aware sandbox where available. Network-capable shell
clients and secret-exposing environment reads are rejected. The dedicated
outbound request tool validates destinations and does not follow redirects.

## Provider and state boundaries

Provider resolution is environment override, explicit config path, then the
default owner-only `~/.kagent/config/provider.json`. Provider snapshots sent to
Ink expose configuration booleans and model labels, never the API key.

`KAGENT_HOME` relocates the user-level config, state, cache, and migration
marker. The default state includes per-session memory, per-session pending
approvals, patch checkpoints, managed runtime cache, and update metadata.
Project data under `$PWD/.kagent` remains separate from the user-level root.
State writers create owner-only directories, use atomic replacement, and reject
unsafe file types or symlink parents.

## Local observability and release artifacts

One-shot `--trace-dir` files contain the redacted runtime record.
`kagent-trace-replay` projects a compact summary and timeline;
`kagent-trace-prune` applies age, count, and status retention rules.
`kagent-metrics` summarizes continuous-check JSONL, while
`kagent-release-manifest` records package version, artifact size, and `sha256`
for later verification.

The npm launcher keeps managed Python runtimes immutable and keys them by
platform, architecture, Python ABI, and dependency identity. Publication uses
a private staging directory and atomic final placement. Update metadata is
separate from runtime data, and stable/latest and beta/next channels map to npm
distribution tags.
