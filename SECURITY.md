# Security Policy

## Supported Versions

The actively maintained version is `0.1.x`. Security fixes target the current
`main` branch and must pass `scripts/run_checks.sh` before release.

## Reporting a Vulnerability

Report vulnerabilities privately to the project maintainer before opening a
public issue. Include the affected version or commit, reproduction steps,
expected and observed behavior, and relevant logs with secrets removed. Do not
include API keys, URL credentials, private session state, or full trace files in
a public report.

## Local workspace and approval boundary

kagent operates on the local workspace where it was launched. File tools
canonicalize and validate paths, reject path traversal, and refuse unsafe
symlink files or parent directories. Reads and writes remain inside the active
workspace boundary; reviewed patch operations record the affected paths and
use transactional replacement where supported.

Workspace mutations remain subject to path, transaction, and size constraints,
but `apply_patch` and `workspace_write` are allowed by the default
`RuntimePolicy` and do not inherently pause for approval. Tools outside the
active allowlist, including `http_request`, `open_url`, `open_app`,
`shell_command`, `workspace_restore`, and `revert_patch`, enter the approval
flow when they are not in the active allowlist. The prompt describes the action
and target without exposing raw internal tool input. Approval applies only to
the named pending action. Rejection completes the request without executing it,
and an interrupted approved action is not silently replayed when side-effect
state is uncertain.

## Bounded shell and bounded network controls

Shell commands are non-interactive, time-bounded, output-bounded, and executed
with a minimal environment that excludes provider secrets. The working
directory stays inside the local workspace. Destructive commands,
secret-exposing environment reads, pipe-to-shell installers, network-capable
shell clients, and common inline network APIs are rejected. An OS sandbox is
used where available; otherwise the runtime reports the softer confinement
boundary in its observation.

Outbound requests use a dedicated approval-gated tool. Destination validation
rejects private, loopback, link-local, credential-bearing, and secret-like
targets. Redirect following is disabled, and response size and execution time
are bounded.

## Secret redaction and provider configuration

Provider setup stores configuration at `~/.kagent/config/provider.json` by
default. The file is owner-only, and provider snapshots sent to Ink expose only
configuration status, provider label, endpoint presence, model, and API-key
presence. The secret value is never included.

Runtime text, local session memory, approval summaries, trace data, and
runtime/presentation content apply secret redaction for common API keys,
credential headers, bearer-like values, and URL credentials before user-visible
reuse or persistence. Keep credentials in the provider file, environment, or a
local secret manager; do not place them in goals, metadata, tags, workspace
files, or command output.

## Owner-only session state and trace files

The default user state is below `~/.kagent`:

```text
~/.kagent/config/provider.json
~/.kagent/state/sessions/
~/.kagent/state/pending-approvals/
~/.kagent/state/patches/
~/.kagent/cache/npm-python/
```

Set `KAGENT_HOME` to relocate the complete user-level boundary. By default, each
Ink launch generates fresh session-memory and pending-approval paths. Explicit
`KAGENT_SESSION_MEMORY_PATH` and `KAGENT_PENDING_APPROVAL_PATH` values can reuse
paths across launches or be managed by an embedding client. A child restart in
the active Ink client keeps the active paths. An approval marked as executing is
not replayed automatically after interruption.

Session-memory and pending-approval readers and writers require owner-only
state and reject symlink files and symlink parents. Their directories are
created or tightened to `0700`, and private JSON state is written as `0600`
through same-directory temporary files followed by atomic replacement.

Trace persistence separately creates or tightens its output directory to
`0700`, sanitizes generated names, writes an owner-only temporary file, and
atomically replaces the final trace. `kagent-trace-replay` follows normal
filesystem path resolution when reading a supplied file, so use it only with a
trusted, owner-controlled path; it does not provide the session-state symlink
checks described above.

## Managed runtime integrity

The managed runtime integrity boundary starts with the npm launcher, which
prepares an immutable Python environment under the resolved
Kagent cache. Its identity includes platform, architecture, Python ABI, and the
dependency hash. Preparation happens in a private staging directory and final
publication is atomic, preventing partially installed environments from being
selected by another launcher.

Release artifacts can be recorded with `kagent-release-manifest`. Verification
checks package name, version, artifact count, file type, size, and `sha256`
before the artifact is trusted. Treat a mismatch as a local supply-chain or
artifact-handling failure and rebuild from a clean source checkout.

Update channels are limited to the npm stable/latest and beta/next tags. The
launcher invokes fixed package-manager arguments for checks and upgrades, keeps
update metadata separate from session state, and never imports secrets into the
managed runtime cache key.
