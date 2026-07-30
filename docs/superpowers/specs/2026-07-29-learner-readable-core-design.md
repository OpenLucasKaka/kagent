# Kagent learner-readable core design

## Goal

Make the code itself understandable to a developer who knows basic Python and
TypeScript but is new to LangGraph and Ink. A learner should be able to follow
one direction from CLI entry to runtime execution without reading generated
files, guessing ownership, or jumping between schema and handler definitions.

Documentation is not a substitute for the result. The source tree, Module
names, Interfaces, file organization, and concise comments are the learning
surface.

## Non-goals

- Do not replace Ink or Python.
- Do not add another transport, runtime, or interactive path.
- Do not rewrite mature safety behavior while moving it.
- Do not split files solely to satisfy a line-count target.
- Do not create one Module per function, request type, view, or tool.
- Do not add compatibility wrappers for private internal paths.
- Do not change the npm bin, JSONL protocol, or public Python Interface.

## Architecture principles

Each Module owns one concept and exposes one Interface. Internal files are
justified only when deleting them would force knowledge back into multiple
callers. This deletion test prevents shallow pass-through Modules.

Public Seams stay small:

- Node routing: `launchKagent`.
- Node/Python transport: `RuntimeSessionClient` and JSONL events.
- Python session: `StdioRuntimeSession.handle`.
- Python runtime: `run_runtime_agent`.
- Tools: `default_runtime_tools`, metadata, and execution.
- Providers: the existing `kagent.providers.llm` facade.

Private Implementation is reorganized to increase Locality. Existing deep
Modules such as the runtime client, update manager, workspace, sandbox, action
graph, checkpoint state, and operations commands remain intact.

## Target Node structure

```text
npm/src/
├── launcher.ts
├── ink-runner.tsx
├── App.tsx
├── interaction.ts
├── terminal-layout.ts
├── ink-views.tsx
├── runtime-client.ts
├── protocol.ts
├── python-runner.ts
├── update-manager.ts
└── focused supporting state/text Modules
```

### App and interaction

`App.tsx` becomes a React/Ink Adapter. It subscribes to terminal input and
runtime events, executes effect intents, owns timers and resize effects, and
assembles the view. It does not implement the mode-aware key matrix.

`interaction.ts` owns editor state, command selection, approval choice and
details, provider setup, transcript position, and submit locking. Its pure
Interface accepts normalized input or lifecycle events and returns the next
state plus a small set of effect intents such as run, steer, cancel, configure,
approve, command, or exit. Tests exercise transitions without fake React hook
indexes.

`editor.ts`, terminal text/width logic, transcript state, and the runtime client
remain deep Modules. Small approval and command helpers may become private
Interaction Implementation when their deletion test shows a single caller and
no independent Leverage.

### Terminal presentation

`terminal-layout.ts` owns pure geometry: row budgets, prompt viewport, rendered
cursor coordinates, and terminal escape movement. It has no React dependency.

`ink-views.tsx` owns the terminal views as one cohesive rendering Module. Ink
dependencies are bound once; each view receives domain props instead of
repeated `React`, `Box`, and `Text` plumbing. Views are not split into one file
each.

Session state types move out of view ownership so state Modules never import a
rendering Module.

### Managed Python runtime

`npm/src/python-runner.ts` becomes the single authored source for the managed
runtime. `npm/lib/python-runner.js` becomes TypeScript output like every other
file in `npm/lib`.

The migration is behavior-preserving. Python discovery, cache identity,
owner-only paths, symlink rejection, embedded secure-filesystem helper,
immutable publication, concurrency behavior, and version fast-path remain
unchanged. The first commit is an equivalent typed migration; safety
Implementation is not redesigned in the same commit.

## Target Python structure

```text
src/kagent/
├── cli/
│   ├── main.py
│   ├── stdio_runtime.py
│   └── runtime_session.py
├── runtime/
│   ├── agent.py
│   ├── run_coordinator.py
│   ├── plan.py
│   ├── action_graph.py
│   ├── checkpoint_state.py
│   ├── tools.py
│   └── _tools/
│       ├── contract.py
│       ├── files.py
│       ├── workspace.py
│       ├── effects.py
│       ├── structured.py
│       └── skills.py
└── providers/
    ├── llm.py
    └── _llm/
        ├── config.py
        └── openai_compatible.py
```

### JSONL Adapter and runtime session

`stdio_runtime.py` owns only line parsing, control-request dispatch while a run
is active, event serialization, process startup, and shutdown flushing.

`runtime_session.py` owns active, pending-approval, and idle lifecycle state. It
handles run, cancel, steer, approval, provider, memory, and command requests
through one `handle` Interface. Approval continuation is documented beside its
Implementation as a new run with a resumable plan, not an in-place continuation.

The real stdin Adapter must deliver both cancellation and steering during an
active run. A regression test covers the current steering-blocking defect.

### Plan and run coordinator

`plan.py` owns action and observation types, strict parsing, dependency
validation, `$from_action` materialization, JSON Pointer resolution, and
dependency event metadata. Runtime code does not reimplement plan semantics.

`agent.py` becomes the readable graph composition Module. It exposes the public
runtime Interface, constructs LangGraph nodes and edges, and delegates one run
to the private coordinator.

`run_coordinator.py` owns normalized run configuration and mutable state for one
plan-act-observe-replan cycle: tools, policy, hooks, cancellation, steering,
progress, observations, replanning, answer production, and final result
assembly. It exposes no new package-level Interface.

`action_graph.py` and `checkpoint_state.py` remain separate deep Modules.
Checkpoint handoff tokens, projections, cache stages, consumption, and cleanup
move behind checkpoint-state methods so graph callers do not coordinate raw
dictionaries. Fallback naming describes the normal runtime loop and does not
use legacy terminology.

### Tool facade and private tool groups

`runtime/tools.py` stays the only tool facade imported by runtime and CLI
callers. It merges private tool groups and re-exports the existing Interface.

`runtime/_tools/contract.py` owns `RuntimeToolSpec`, schema validation,
observation wrapping, timeout, policy dispatch, and execution errors. Each
private group stores a tool's schema, spec construction, and handler together:

- `files.py`: project file access and checkpointed patches.
- `workspace.py`: versioned runtime workspace tools.
- `effects.py`: shell, HTTP, URL, and application effects.
- `structured.py`: note, artifact, decision, transform, rubric, and task tools.
- `skills.py`: skill registry and bounded delegation.

No group is public and no group is created per individual tool. Tests execute
through the public facade while behavior cases live beside their domain test
group.

### Providers and user state

`providers/llm.py` remains the stable facade. Private config Implementation owns
source precedence, path validation, persistence, setup choices, and display
metadata. Private transport Implementation owns OpenAI-compatible requests,
stream parsing, retries, diagnostics, and redacted errors. Fake Adapters remain
available through the facade.

User-home path operations absorb the migrate-then-resolve ordering invariant so
provider, memory, approval, and checkpoint callers request a final location and
do not coordinate migration themselves. Security-heavy migration code remains
private and covered by its existing attack/race tests.

## Comment policy

Comments must reduce knowledge a learner otherwise has to reconstruct.

- Each important Module starts with a short purpose, public Interface, call
  direction, and key invariant.
- State machines label phases and explain non-obvious transitions.
- Security comments explain the threat or race being prevented.
- LangGraph comments explain why a node or checkpoint stage exists.
- Comments do not paraphrase syntax or narrate assignments.
- Names and Module ownership are fixed before adding comments.

## Error handling

Public error codes, JSONL event types, CLI exits, approval safety, secret
redaction, and no-replay behavior remain stable. Moving code must not broaden
catch blocks or convert structured errors to generic strings.

The steering regression is fixed at the JSONL Adapter: control requests can
reach an active session without waiting for idle. Tests prove ordering before
run completion.

## Testing strategy

Each refactor is behavior-preserving and lands as an isolated batch:

1. Add source-ownership and dependency-direction tests.
2. Perform the typed runner migration and run all managed-runtime security tests.
3. Extract pure Interaction transitions and reduce App tests to Adapter behavior.
4. Split geometry from views while retaining CJK, wrapping, IME, and cursor tests.
5. Fix JSONL steering with an end-to-end regression test.
6. Deepen plan semantics and checkpoint handoff.
7. Extract the run coordinator without changing `run_runtime_agent` results.
8. Split tool and provider private Implementation behind existing facades.
9. Deepen user-state locations and remove repeated migration ordering.
10. Run the complete Python, TypeScript, Node, CLI, JSONL, package, and smoke
   gates after every high-risk batch.

Temporary diagnosis tests are removed; permanent behavior and Interface tests
remain. Tests do not import private tool groups merely to raise coverage.

## Workspace and delivery

Implementation occurs only in the clean
`refactor/cli-core-simplification` worktree or a child branch from it. The dirty
main checkout is not used as an implementation source. Its user-owned untracked
plan remains untouched.

The incomplete main-checkout TypeScript runner attempt is treated as disposable
workspace residue, not source of truth. It is cleaned only with explicit target
verification and without touching unrelated files.

## Success criteria

- A learner follows one direction from launcher to runtime without reading
  generated JavaScript.
- `App.tsx`, `agent.py`, and `stdio_runtime.py` read as adapters/composition,
  not mixed state machines.
- Tool schemas and handlers are colocated by domain behind one facade.
- Provider config can be understood without reading HTTP retry code.
- No production caller imports a private tool/provider group.
- No generated JavaScript is the only source of a Module.
- Module headers and invariant comments explain the few unavoidable complex
  transitions.
- Existing CLI behavior, public Interfaces, security invariants, and package
  contents pass the complete verification gate.
