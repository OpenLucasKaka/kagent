# Operations Runbook

This runbook covers the local CLI product: daily checks, the Ink terminal,
one-shot automation, the JSONL runtime adapter, local traces and metrics,
release artifacts, and the npm managed runtime.

## Daily local checks

Create the development environment once, then use the repository gate:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
scripts/run_checks.sh
```

For a focused CLI smoke without provider credentials:

```sh
.venv/bin/kagent "local smoke" \
  --runtime-plan '{"actions":[],"final_answer":"ok"}'
.venv/bin/kagent --list-tools
.venv/bin/kagent --graph
```

The result is JSON. A failed runtime result remains inspectable; add
`--fail-on-agent-failure` when a failed status must fail automation.

## Continuous iteration

`scripts/continuous_iterate.sh` repeatedly runs the configured check command,
appends full output to a local log, and writes one compact JSON record per
iteration. Its positional arguments are duration seconds, interval seconds,
log path, and metrics path:

```sh
scripts/continuous_iterate.sh \
  3600 60 /tmp/kagent-continuous.log /tmp/kagent-continuous.jsonl
```

Override the checked command with `KAGENT_CHECK_COMMAND` when isolating a local
failure. Stop the loop normally with Ctrl-C and inspect both files before
discarding them.

## Local metrics and local artifacts

Summarize continuous-check JSONL with:

```sh
kagent-metrics /tmp/kagent-continuous.jsonl
kagent-metrics /tmp/kagent-continuous.jsonl \
  --require-recent-health healthy --output /tmp/kagent-metrics.json
```

The summary reports pass rate, recent health, consecutive passes, malformed
lines, failed iterations, duration, and recommendations. It is a local check
artifact, not a daemon endpoint.

Runtime tools can also create structured local artifacts. Their safe
`runtime/presentation` summary appears in Ink, while full redacted runtime data
is available from a one-shot JSON result or a persisted trace.

## Ink terminal

Bare `kagent` in a TTY starts Ink. Confirm these boundaries during triage:

- the npm launcher starts the UI;
- Ink starts `kagent.cli.stdio_runtime` once for the session;
- the child working directory is the directory where kagent was launched;
- default launches receive generated session-memory and pending-approval paths;
- the transcript renders redacted JSONL events, not child stderr.

By default, those paths are fresh for each Ink launch. Explicit
`KAGENT_SESSION_MEMORY_PATH` and `KAGENT_PENDING_APPROVAL_PATH` values can reuse
paths across launches or be managed by an embedding client. A child restart in
the active Ink client keeps the active paths.

Ctrl-C and Escape request cooperative cancellation. Submitting text during an
active run queues latest-wins steering. Approval prompts accept or reject the
specific pending action; rejection does not run it. `/status`, `/config`,
`/tools`, `/memory`, and `/pwd` are useful local checks, while `/clear` and
`/reset` intentionally discard current session context.

An Ink startup failure is terminal. The launcher prints a concise message and
exits with no Python interactive fallback. Fix the npm install or managed
runtime problem and start a new command.

## One-shot automation

`kagent "goal"` bypasses Ink and returns one JSON object. Common local patterns:

```sh
kagent "summarize the workspace" --max-iterations 3
kagent "prepare an artifact" --trace-dir /tmp/kagent-traces
kagent "tagged run" --tag local-smoke --metadata workflow=manual
kagent --configure
kagent --version
```

Use environment provider configuration for short-lived automation or
`~/.kagent/config/provider.json` for durable local setup. Missing configuration
returns the stable `provider_not_configured` error path rather than asking a
non-interactive caller for secrets.

## JSONL protocol

The JSONL protocol is the private Ink-to-Python adapter and a useful local
diagnostic boundary. Start it from an installed source checkout:

```sh
.venv/bin/python -m kagent.cli.stdio_runtime
```

Successful initialization emits `runtime_ready` first. Initialization failure emits
`runtime_unavailable` and exits. After a successful start, send exactly one JSON
object per line. Supported requests are:

```json
{"type":"run_request","goal":"draft a note","max_iterations":3}
{"type":"approval_response","action_id":"step-1","approved":true}
{"type":"cancel_request","reason":"user requested cancellation"}
{"type":"steer_request","instruction":"focus on the concise answer"}
{"type":"session_command","command":"/status"}
```

Provider setup uses `provider_configure` with `provider`, `base_url`, `model`,
and `api_key`. Never record that input line in a shared log.

Normal event flow is `runtime_ready`, `run_started`, zero or more
`run_progress` events, then `run_completed`, `approval_required`, or
`run_failed`. Safe visible activity is nested in a `presentation` object on a
progress event; the runtime/presentation fields are bounded and redacted.
`runtime_unavailable` means session initialization failed before requests could
run.

## Local session state

Without an override, user data lives below `~/.kagent`; set `KAGENT_HOME` to
move the complete config, state, and cache root. Important paths are:

```text
~/.kagent/config/provider.json
~/.kagent/state/sessions/<session-id>.json
~/.kagent/state/pending-approvals/<session-id>.json
~/.kagent/state/patches/
~/.kagent/cache/npm-python/
~/.kagent/cache/npm-self-update.json
```

Session-memory and pending-approval paths reject symlink files and parents,
require owner-only existing state, and use restrictive directories plus atomic
replacement. Trace persistence creates owner-only files atomically, but trace
persistence and `kagent-trace-replay` should use trusted, owner-controlled paths:
supplied trace directories and files may follow normal filesystem path
resolution. Project runtime assets remain below the active workspace's
`$PWD/.kagent` directory.

## Local trace retention and replay

Persist one-shot traces explicitly:

```sh
kagent "inspect files" --trace-dir /tmp/kagent-traces
kagent-trace-replay /tmp/kagent-traces/RUN_ID.json
```

Pruning is a dry run unless `--delete` is supplied:

```sh
kagent-trace-prune /tmp/kagent-traces \
  --max-age-days 14 --max-count 100 --runtime-only
kagent-trace-prune /tmp/kagent-traces \
  --max-age-days 14 --max-count 100 --runtime-only --delete --fail-on-errors
```

Pending-approval traces are protected by the runtime-only defaults. Review the
JSON summary before deletion; `--fail-on-errors` exits nonzero for unreadable
files or deletion failures.

## Release manifest

Generate `sha256`, size, package, and version records for local release
artifacts, then verify the same files before publishing:

```sh
kagent-release-manifest dist/kagent.whl dist/kagent.tar.gz \
  --output dist/release-manifest.json
kagent-release-manifest --verify dist/release-manifest.json
```

`--verify` exits nonzero for missing files, type errors, count mismatches,
package or version mismatches, or changed size or digest.

## npm managed runtime and updates

The npm package supports macOS and Linux and keeps immutable Python runtimes in
`~/.kagent/cache/npm-python` by default. A dependency or ABI identity change
creates a new directory; a package-only update reuses the matching environment.
Do not edit a published runtime directory in place.

Stable releases use stable/latest and prereleases use beta/next. Select with
`KAGENT_UPDATE_CHANNEL=stable|latest|beta|next`. A bare TTY launch checks at
most every 24 hours unless `KAGENT_NO_SELF_UPDATE=1` is set.

```sh
kagent update --check
kagent upgrade
```

The explicit commands print JSON. Update metadata lives at
`~/.kagent/cache/npm-self-update.json` and can be removed if a local cache entry
is corrupt; the next check recreates it.

## Failure triage

Start with the narrowest boundary:

1. If `kagent "goal"` fails, rerun with `--runtime-plan` to separate provider
   configuration from the local runtime and tools.
2. For `provider_not_configured`, run `kagent --configure` or inspect the
   redacted `/config` view in Ink.
3. For `runtime_unavailable`, inspect owner-only state paths, permissions, and
   symlink parents, then rerun the stdio module directly to read its first JSONL
   event.
4. For an Ink startup failure, reinstall or rebuild the npm package; do not
   expect another terminal UI to take over.
5. For a trace failure, replay the file, then dry-run pruning with
   `--fail-on-errors` before changing retention.
6. For a release artifact failure, rerun manifest `--verify` against the exact
   files intended for publication.
