# Kagent CLI Core Simplification

## Goal

Return Kagent to its intended shape: an Ink-based local CLI with a Python
LangGraph runtime. Remove product surfaces, infrastructure integrations, and
duplicate terminal implementations that are not used by the CLI.

This is the first simplification phase. It removes entire unused capabilities
before restructuring the remaining runtime, so later refactors operate on the
smallest valid system.

## Confirmed Product Decisions

- Ink remains the only interactive terminal UI.
- Python remains the LangGraph runtime and tool execution engine.
- `kagent "goal"` remains as a non-interactive one-shot command for scripts.
- The Python classic interactive terminal and `--classic` are removed.
- The `kagent-serve` HTTP product surface is removed completely.
- Redis, Milvus, and Kafka integrations are removed.
- Local session memory, local workspace tools, approvals, cancellation,
  steering, provider setup, and the JSONL protocol remain.

## Target Architecture

```text
interactive user
    -> npm launcher
    -> Ink UI
    -> JSONL stdio adapter
    -> Python runtime session
    -> LangGraph runtime
    -> local tools and local state

automation user
    -> npm launcher
    -> Python one-shot CLI
    -> LangGraph runtime
    -> local tools and local state
```

There is one interactive UI, one Python runtime, and one tool execution path.
The JSONL seam remains because it has two real adapters: the Ink client and the
Python runtime process. The one-shot CLI calls the same runtime directly but
does not implement a second terminal session.

## Removal Scope

### HTTP product surface

Remove the complete Python HTTP package, the `kagent-serve` console and npm
entrypoints, HTTP-only tests, OpenAPI generation, HTTP authentication, rate
limiting, idempotency, metrics endpoints, distributed cancellation, runtime
fleet queries, approval queues, and service recovery.

Remove Docker, deployment, operations, acceptance, and production-readiness
material only when it exists solely to support the removed HTTP process.
Packaging and release checks required to publish and install the CLI remain.

### Duplicate Python terminal

Remove the classic Python interactive loop, presentation formatting, terminal
input handling, approval replay UI, `--classic`, and the mandatory
`prompt_toolkit` dependency.

Keep the Python one-shot parser, deterministic runtime-plan support, graph/tool
inspection needed by scripts, provider configuration support, trace output,
and the stdio runtime used by Ink.

Shared slash-command behavior remains owned by Python and is exposed to Ink
through the existing JSONL session-command protocol. No command behavior may
be duplicated in Node and Python.

### External infrastructure

Remove Redis memory, Milvus vector memory, Kafka audit hooks, embedding-provider
configuration used only by those integrations, their runtime tools, environment
variables, diagnostics, documentation, and tests.

Keep local conversation memory and local file-backed state. No replacement
database or message broker is introduced.

## Preserved CLI Behaviour

- A bare interactive `kagent` opens Ink.
- Ink provider setup continues to work.
- Ink can run, steer, cancel, and approve runtime actions.
- Session memory remains isolated per Ink launch and survives one controlled
  Python child restart.
- `kagent "goal"` runs once and returns a compact result.
- Deterministic fake-plan tests continue to run without network credentials.
- Local file tools, patch checkpoints, browser/app tools, bounded shell tools,
  planning tools, skills, and delegation remain unless a later runtime review
  proves that a specific tool is redundant.
- npm update channels and immutable Python runtime installation remain.

## Error Handling

Removing fallback paths must not hide failures. If Ink cannot start, the
launcher returns a concise failure instead of silently entering the deleted
classic UI. One-shot failures continue to use structured Python exit codes and
messages. JSONL protocol errors continue to become typed runtime events rather
than raw tracebacks in the terminal.

References to removed environment variables or commands must fail clearly or
be removed from public help; they must not be accepted and ignored.

## Testing Strategy

Implementation proceeds in deletion-sized batches with a green baseline after
each batch:

1. Remove HTTP entrypoints and HTTP-only code, tests, and documentation.
2. Remove external infrastructure integrations and their runtime parameters.
3. Remove the Python classic terminal and route all interactive use to Ink.
4. Remove generated or duplicate test coverage that no longer crosses a real
   interface.
5. Run the complete Python suite, TypeScript build and Node tests, lint,
   compile checks, package checks, and deterministic CLI smoke tests.

Tests should verify public interfaces: npm launcher selection, JSONL protocol,
one-shot CLI, runtime execution, tool policy, local persistence, and package
installation. Tests that exist only to preserve removed private helpers are
deleted rather than rewritten.

## Migration and Compatibility

This is an intentional breaking release:

- `kagent-serve` is no longer installed.
- `--classic` is rejected.
- HTTP-related and external-backend environment variables are removed.
- Existing local provider config, session files, prompt history, patch
  checkpoints, and npm update metadata remain compatible.

Git history is the recovery path for removed platform code. No compatibility
shims or deprecated pass-through modules are retained, because they would
preserve the complexity this change is intended to remove.

## Follow-up Simplification

After this phase is fully green, perform a second architecture review of only
the remaining CLI core. That review will deepen the runtime session, reduce the
large agent loop, rationalize the default tool set, remove pass-through modules,
and stop tracking generated JavaScript where release tooling can build it.

Those runtime changes are deliberately excluded from this first deletion phase:
mixing behavioural runtime refactors with large product-surface deletion would
make failures harder to isolate and would weaken the verification signal.

## Success Criteria

- The repository exposes one interactive UI: Ink.
- The repository contains no HTTP server product surface.
- The runtime contains no Redis, Milvus, Kafka, or embedding-memory path.
- Python has no interactive terminal renderer or `prompt_toolkit` dependency.
- Interactive and one-shot CLI paths both use the same LangGraph runtime.
- All remaining public behaviour is documented and verified through real
  interfaces.
- Source and test line counts decrease materially without weakening retained
  CLI behaviour.
