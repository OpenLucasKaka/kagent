# Kagent Learner-Readable Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganize the retained Kagent CLI so a developer with basic Python and TypeScript can follow one source-only path from the npm launcher to LangGraph tool execution.

**Architecture:** Preserve every public Interface and deepen private Modules. Node gains a pure Interaction state machine, separated terminal geometry/views, and a typed managed-runtime source. Python separates JSONL transport from session lifecycle, graph composition from run coordination, and public tool/provider facades from private domain Implementation.

**Tech Stack:** Node.js 18+, TypeScript, React 18, Ink 5, Python 3.9+, LangGraph 0.6, pytest, Ruff, Node test runner, npm packaging.

---

## File ownership map

**Node create**

- `npm/src/python-runner.ts`: sole authored managed-Python runtime source.
- `npm/src/interaction.ts`: pure terminal Interaction state and effect intents.
- `npm/src/interaction.test.ts`: mode/input transition behavior.
- `npm/src/terminal-layout.ts`: terminal geometry and cursor math.
- `npm/src/terminal-layout.test.ts`: geometry, CJK, wrapping, and IME behavior.
- `npm/src/ink-views.tsx`: bound Ink view rendering.
- `npm/src/ink-views.test.tsx`: user-visible rendering behavior.

**Python create**

- `src/kagent/cli/runtime_session.py`: JSONL Runtime session lifecycle.
- `src/kagent/runtime/plan.py`: plans, observations, dependencies, and JSON Pointer semantics.
- `src/kagent/runtime/run_coordinator.py`: one run's plan-act-observe-replan state.
- `src/kagent/runtime/_tools/`: private tool contract and domain groups.
- `src/kagent/providers/_llm/`: private provider config and transport Implementation.

**Delete after migration**

- `src/kagent/runtime/types.py` after all imports use `runtime.plan`.
- `src/kagent/runtime/checkpoint_storage.py` after its only caller owns the Implementation.
- `npm/src/ui-components.tsx` after geometry and views have real owners.
- `npm/src/ui-components.test.ts` after behavior moves to the two focused tests.
- Hand-authored `npm/lib/python-runner.js`; `npm run build:cli` immediately regenerates it.

**Stable Interfaces**

- npm bin `kagent`, `launchKagent`, `RuntimeSessionClient`, and JSONL protocol.
- `StdioRuntimeSession.handle`, `run_runtime_agent`, runtime topology, tool facade, and provider facade.
- CLI flags, event/error codes, approvals, cancellation, steering, state formats, and package files.

### Task 1: Lock source ownership and dependency direction

**Files:**

- Modify: `tests/test_npm_package.py`
- Modify: `tests/test_runtime_module_boundaries.py`
- Modify: `npm/src/app-state.ts`
- Modify: `npm/src/provider-setup.ts`
- Modify: `npm/src/terminal-text.ts`
- Modify: `npm/src/ui-components.tsx`

- [ ] **Step 1: Add failing source-direction tests**

Add exact assertions that Node state does not import views, provider setup uses the shared grapheme function, and the Python checkpoint contract does not import the full tool registry:

```python
def test_source_ownership_keeps_state_and_contracts_independent():
    app_state = Path("npm/src/app-state.ts").read_text()
    provider_setup = Path("npm/src/provider-setup.ts").read_text()
    checkpoint_state = Path("src/kagent/runtime/checkpoint_state.py").read_text()

    assert 'from "./ui-components"' not in app_state
    assert 'from "./terminal-text"' in provider_setup
    assert "from kagent.runtime.tools import RuntimeToolSpec" not in checkpoint_state
```

- [ ] **Step 2: Run the new test and verify the ownership failures**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_npm_package.py tests/test_runtime_module_boundaries.py
```

Expected: FAIL on at least the state/view or checkpoint/tools dependency assertion.

- [ ] **Step 3: Move concept types and delete duplicate grapheme code**

Define `AgentStatus` beside `AppRuntimeState` in `app-state.ts`, import it from there in views/App, and import the single shared function in provider setup:

```ts
export type AgentStatus =
  | "starting" | "idle" | "thinking" | "cancelling"
  | "approval" | "configuring" | "error";

import {splitGraphemes} from "./terminal-text";
```

Move `RuntimeToolSpec` to the private contract in Task 10; until then use a
type-only protocol in `checkpoint_state.py` guarded by `TYPE_CHECKING` so
importing graph state does not construct the registry.

- [ ] **Step 4: Run focused checks**

Run:

```bash
npm run build:cli
.venv/bin/python -m pytest -q tests/test_npm_package.py tests/test_runtime_module_boundaries.py
.venv/bin/python -m ruff check src tests
```

Expected: TypeScript compiles, focused tests pass, Ruff exits 0.

- [ ] **Step 5: Commit**

```bash
git add npm/src/app-state.ts npm/src/provider-setup.ts npm/src/terminal-text.ts \
  npm/src/ui-components.tsx src/kagent/runtime/checkpoint_state.py \
  tests/test_npm_package.py tests/test_runtime_module_boundaries.py
git commit -m "refactor(core): clarify source ownership"
```

### Task 2: Make the managed Python runner typed source

**Files:**

- Create: `npm/src/python-runner.ts`
- Regenerate: `npm/lib/python-runner.js`
- Modify: `npm/src/launcher.ts`
- Modify: `npm/src/runtime-client.ts`
- Modify: `tests/test_npm_package.py`
- Modify: `docs/project-structure.md`

- [ ] **Step 1: Add a failing build-recovery test**

Add a test that copies `npm/src`, `tsconfig.json`, and the required package metadata to a temporary root, compiles it, and asserts `npm/lib/python-runner.js` is created and exports the three runtime operations:

```python
assert Path("npm/src/python-runner.ts").is_file()
source = Path("npm/src/python-runner.ts").read_text()
assert "export function ensurePythonRuntime" in source
assert "export function spawnPythonModule" in source
assert "export function runPythonEntrypoint" in source
```

- [ ] **Step 2: Run the source test and verify it fails**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_npm_package.py -k python_runner
```

Expected: FAIL because `npm/src/python-runner.ts` does not exist.

- [ ] **Step 3: Perform an equivalent strict TypeScript migration**

Move the complete runner Implementation to `npm/src/python-runner.ts`. Preserve the embedded Python helper byte-for-byte and type the external Interface:

```ts
export interface PythonRuntime {
  root: string;
  version: string;
  venvDir: string;
  pythonPath: string;
}

export function ensurePythonRuntime(): PythonRuntime;
export function spawnPythonModule(
  moduleName: string,
  args?: string[],
  options?: childProcess.SpawnOptions,
): childProcess.ChildProcess;
export function runPythonEntrypoint(commandName: "kagent", args: string[]): void;
```

Export typed update-state storage instead of `_internals`; launcher imports named functions. Keep test-only internals in an explicitly typed `_internals` object until their security tests are converted.

- [ ] **Step 4: Prove generated output and safety behavior**

Run:

```bash
npm run build:cli
node --check npm/lib/python-runner.js
.venv/bin/python -m pytest -q tests/test_npm_package.py
npm run check
```

Expected: build regenerates the runner; all managed path, permission, concurrency, identity, and launcher tests pass.

- [ ] **Step 5: Commit**

```bash
git add npm/src/python-runner.ts npm/lib/python-runner.js npm/src/launcher.ts \
  npm/src/runtime-client.ts tests/test_npm_package.py docs/project-structure.md
git commit -m "refactor(npm): generate the managed Python runner from TypeScript"
```

### Task 3: Extract the pure terminal Interaction Module

**Files:**

- Create: `npm/src/interaction.ts`
- Create: `npm/src/interaction.test.ts`
- Modify: `npm/src/App.tsx`
- Modify: `npm/src/app-state.ts`
- Modify: `npm/src/commands.ts`
- Modify: `npm/src/approval-choice.ts`
- Modify: `npm/src/provider-setup.ts`
- Modify: `npm/src/App.test.tsx`

- [ ] **Step 1: Add failing pure transition tests**

Cover duplicate submit, Ctrl+C, Ctrl+O, approval selection, command completion, provider setup, history, and steering without React:

```ts
test("turns an idle Enter into one run effect", () => {
  const state = createInteractionState({editor: "explain the graph"});
  const next = reduceInteraction(state, {type: "key", key: {name: "return"}});
  assert.deepEqual(next.effects, [{type: "run", goal: "explain the graph"}]);
  assert.equal(next.state.submitPending, true);
});
```

- [ ] **Step 2: Run and verify the missing Module failure**

Run:

```bash
npm run build:cli
node --test npm/lib/interaction.test.js
```

Expected: TypeScript FAIL because `interaction.ts` exports do not exist.

- [ ] **Step 3: Implement one pure state/effect Interface**

Use discriminated unions; do not expose one function per key:

```ts
export type InteractionEffect =
  | {type: "run"; goal: string}
  | {type: "steer"; instruction: string}
  | {type: "cancel"}
  | {type: "approval"; actionId: string; approved: boolean}
  | {type: "configure"; config: ProviderConfiguration}
  | {type: "command"; command: string}
  | {type: "exit"};

export function reduceInteraction(
  state: InteractionState,
  event: InteractionEvent,
): {state: InteractionState; effects: InteractionEffect[]} { /* exhaustive switch */ }
```

Move mode transitions behind this Interface. `App.tsx` keeps hooks, subscriptions, timers, runtime calls, and view assembly only.

- [ ] **Step 4: Run transition and Adapter tests**

Run:

```bash
npm run check
.venv/bin/python -m pytest -q tests/test_npm_package.py
```

Expected: all Node tests and package source tests pass.

- [ ] **Step 5: Commit**

```bash
git add npm/src/interaction.ts npm/src/interaction.test.ts npm/src/App.tsx \
  npm/src/App.test.tsx npm/src/app-state.ts npm/src/commands.ts \
  npm/src/approval-choice.ts npm/src/provider-setup.ts
git commit -m "refactor(ink): isolate terminal interaction state"
```

### Task 4: Separate terminal geometry from bound Ink views

**Files:**

- Create: `npm/src/terminal-layout.ts`
- Create: `npm/src/terminal-layout.test.ts`
- Create: `npm/src/ink-views.tsx`
- Create: `npm/src/ink-views.test.tsx`
- Modify: `npm/src/App.tsx`
- Delete: `npm/src/ui-components.tsx`
- Delete: `npm/src/ui-components.test.ts`

- [ ] **Step 1: Move tests first and make imports fail**

Geometry tests import `createTerminalLayout`, viewport, and cursor control from `terminal-layout`. View tests import a single factory:

```ts
const views = createInkViews({React, Box, Text});
const rendered = views.StatusLine({status: "thinking", statusText: "Planning"});
assert.match(renderText(rendered), /Planning/);
```

- [ ] **Step 2: Run build and confirm missing ownership Modules**

Run:

```bash
npm run build:cli
```

Expected: FAIL on missing `terminal-layout` or `ink-views` imports.

- [ ] **Step 3: Move Implementation without changing behavior**

Move rows, viewport, cursor, ANSI, and placeholder predicates to the pure geometry Module. Bind Ink once:

```ts
export function createInkViews({React, Box, Text}: InkViewDependencies) {
  return {Header, ProviderSetupPanel, MessageList, RuntimeActivityWorkspace,
    ApprovalPanel, CommandPalette, StatusLine, PromptLine, NarrowTerminal};
}
```

Add short Module comments stating purpose, Interface, call direction, and cursor/IME invariants. Remove the old Module only after no imports remain.

- [ ] **Step 4: Run full Node behavior checks**

Run:

```bash
npm run check
rg -n 'ui-components' npm/src tests && exit 1 || true
```

Expected: 0 test failures and no source references to the deleted Module.

- [ ] **Step 5: Commit**

```bash
git add -A npm/src
git commit -m "refactor(ink): separate terminal layout from views"
```

### Task 5: Fix live JSONL steering before moving session code

**Files:**

- Modify: `tests/test_stdio_runtime.py`
- Modify: `src/kagent/cli/stdio_runtime.py`

- [ ] **Step 1: Add the real-Adapter regression test**

Use a blocking fake provider, send `run_request` followed by `steer_request`
through `run_stdio_runtime`, and assert `run_steer_queued` is emitted before
`run_completed`.

```python
event_types = [json.loads(line)["type"] for line in stdout.getvalue().splitlines()]
assert event_types.index("run_steer_queued") < event_types.index("run_completed")
```

- [ ] **Step 2: Run the regression test and verify it fails or times out**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_stdio_runtime.py -k live_steering
```

Expected: FAIL because the stdin Adapter waits for idle before steering.

- [ ] **Step 3: Dispatch both active-run control requests immediately**

Replace the cancel-only exception with one named predicate:

```python
def _is_live_control_request(request: Request) -> bool:
    return request.get("type") in {"cancel_request", "steer_request"}
```

Only non-control requests wait for idle. Keep session-side validation unchanged.

- [ ] **Step 4: Run stdio and runtime steering tests**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_stdio_runtime.py tests/test_runtime.py -k 'steer or steering or stdio_runtime'
.venv/bin/python -m ruff check src/kagent/cli/stdio_runtime.py tests/test_stdio_runtime.py
```

Expected: regression and existing direct-session tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/kagent/cli/stdio_runtime.py tests/test_stdio_runtime.py
git commit -m "fix(cli): deliver live steering over JSONL"
```

### Task 6: Separate JSONL transport from Runtime session lifecycle

**Files:**

- Create: `src/kagent/cli/runtime_session.py`
- Modify: `src/kagent/cli/stdio_runtime.py`
- Modify: `tests/test_stdio_runtime.py`
- Modify: `tests/test_runtime_module_boundaries.py`

- [ ] **Step 1: Add ownership tests**

```python
from kagent.cli.runtime_session import StdioRuntimeSession

def test_stdio_module_is_transport_and_session_has_lifecycle_ownership():
    assert StdioRuntimeSession.__module__ == "kagent.cli.runtime_session"
    source = Path("src/kagent/cli/stdio_runtime.py").read_text()
    assert "threading.Thread" not in source
    assert "class PendingApproval" not in source
```

- [ ] **Step 2: Run and verify the import fails**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_module_boundaries.py -k session
```

Expected: collection FAIL because `runtime_session.py` is missing.

- [ ] **Step 3: Move lifecycle Implementation behind the existing Interface**

Move `PendingApproval`, `ActiveRun`, `StdioRuntimeSession`, approval presentation,
provider request resolution, and completion shaping to `runtime_session.py`.
Keep `main`, `run_stdio_runtime`, `_parse_request`, and `_emit` in the transport
Adapter. Add Module docstrings that state call direction and lifecycle phases.

- [ ] **Step 4: Run complete session behavior**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_stdio_runtime.py tests/test_pending_approval.py tests/test_runtime_module_boundaries.py
.venv/bin/python -m ruff check src/kagent/cli tests/test_stdio_runtime.py
```

Expected: all session, approval restart, flush, control, provider, and memory tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/kagent/cli/stdio_runtime.py src/kagent/cli/runtime_session.py \
  tests/test_stdio_runtime.py tests/test_runtime_module_boundaries.py
git commit -m "refactor(cli): separate JSONL transport from session state"
```

### Task 7: Make the Plan Module own dependency semantics

**Files:**

- Create: `src/kagent/runtime/plan.py`
- Delete: `src/kagent/runtime/types.py`
- Modify: `src/kagent/runtime/agent.py`
- Modify: `src/kagent/runtime/action_graph.py`
- Modify: `src/kagent/runtime/approval.py`
- Rename/modify: `tests/test_runtime_types.py` to `tests/test_runtime_plan.py`
- Modify: `tests/test_runtime.py`

- [ ] **Step 1: Move dependency behavior tests to the future owner**

Test materialization directly through one Plan Interface, including nested lists,
JSON Pointer escapes, missing observations, undeclared dependencies, and bounds:

```python
resolved = resolve_action_input(
    action,
    observations={"read": {"output": {"items": [{"name": "kagent"}]}}},
)
assert resolved == {"text": "kagent"}
```

- [ ] **Step 2: Run the new plan tests and verify missing exports**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_plan.py
```

Expected: collection FAIL on `kagent.runtime.plan` or `resolve_action_input`.

- [ ] **Step 3: Move complete plan semantics into one Module**

Move `AgentAction`, `AgentPlan`, `AgentObservation`, strict parsing, dependency
validation, resolution, materialization, and JSON Pointer walking. The runtime
uses a small result instead of private helpers:

```python
@dataclass(frozen=True)
class ResolvedActionInput:
    value: dict[str, Any]
    dependency_ids: list[str]

def resolve_action_input(
    action: AgentAction,
    observations: Mapping[str, AgentObservation],
) -> ResolvedActionInput:
    ...
```

Update all imports atomically, then delete `types.py`; do not retain a forwarding
compatibility Module for a private path.

- [ ] **Step 4: Run plan and runtime dependency tests**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_plan.py tests/test_runtime.py \
  -k 'plan or depend or approval'
.venv/bin/python -m ruff check src/kagent/runtime tests/test_runtime_plan.py
rg -n 'runtime\.types' src tests && exit 1 || true
```

Expected: tests pass and no old import remains.

- [ ] **Step 5: Commit**

```bash
git add -A src/kagent/runtime tests/test_runtime.py tests/test_runtime_plan.py tests/test_runtime_types.py
git commit -m "refactor(runtime): concentrate plan semantics"
```

### Task 8: Deepen checkpoint handoff and remove raw cache choreography

**Files:**

- Modify: `src/kagent/runtime/checkpoint_state.py`
- Modify: `src/kagent/runtime/action_graph.py`
- Modify: `src/kagent/runtime/agent.py`
- Modify: `tests/test_runtime_module_boundaries.py`
- Modify: `tests/test_runtime.py`

- [ ] **Step 1: Add failing handoff safety tests**

Test the planned, prepared, and executing phases through a named owner without
inspecting three raw dictionaries:

```python
handoff = CheckpointHandoff()
token, projection = handoff.store_planned(sensitive_plan)
assert "secret-value" not in json.dumps(projection)
assert handoff.consume_planned(token) == sensitive_plan
assert handoff.consume_planned(token) is None
```

- [ ] **Step 2: Run and verify the missing handoff owner**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_module_boundaries.py tests/test_runtime.py -k checkpoint
```

Expected: FAIL because `CheckpointHandoff` is undefined.

- [ ] **Step 3: Implement a single private handoff owner**

```python
class CheckpointHandoff:
    """Keeps original action data in-process while checkpoints see projections."""

    def store_planned(self, plan: dict[str, Any]) -> tuple[str, dict[str, Any]]: ...
    def prepare_action(self, token: str, action: dict[str, Any]) -> str: ...
    def mark_executing(self, token: str) -> str: ...
    def consume_executing(self, token: str) -> dict[str, Any] | None: ...
    def clear(self) -> None: ...
```

Store this owner as one context value. `action_graph.py` requests transitions
instead of knowing cache names. Rename `legacy` state/outcome values to
`runtime_loop_fallback` in source and tests.

- [ ] **Step 4: Run resume, redaction, and no-replay tests**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime.py tests/test_runtime_module_boundaries.py \
  -k 'checkpoint or resume or sensitive or replay or fallback'
.venv/bin/python -m ruff check src/kagent/runtime tests/test_runtime.py
```

Expected: all checkpoint phases retain current redaction and side-effect behavior.

- [ ] **Step 5: Commit**

```bash
git add src/kagent/runtime/checkpoint_state.py src/kagent/runtime/action_graph.py \
  src/kagent/runtime/agent.py tests/test_runtime.py tests/test_runtime_module_boundaries.py
git commit -m "refactor(runtime): encapsulate checkpoint handoff"
```

### Task 9: Extract one private Run coordinator

**Files:**

- Create: `src/kagent/runtime/run_coordinator.py`
- Modify: `src/kagent/runtime/agent.py`
- Modify: `src/kagent/runtime/action_graph.py`
- Modify: `tests/test_runtime_module_boundaries.py`
- Modify: `tests/test_runtime.py`

- [ ] **Step 1: Lock the graph/composition Interface**

Add a source ownership test and retain runtime result behavior tests:

```python
def test_agent_module_composes_graph_and_coordinator_owns_run_loop():
    agent_source = Path("src/kagent/runtime/agent.py").read_text()
    coordinator_source = Path("src/kagent/runtime/run_coordinator.py").read_text()
    assert "def build_runtime_graph(" in agent_source
    assert "class RunCoordinator" in coordinator_source
    assert "def _run_runtime_agent_loop(" not in agent_source
```

- [ ] **Step 2: Run and verify the missing coordinator**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_module_boundaries.py -k coordinator
```

Expected: FAIL because the Module is absent.

- [ ] **Step 3: Move mutable run state and remove duplicate initialization**

Use one configuration and coordinator. Keep the class private to the runtime
package and keep `run_runtime_agent` as the external Seam:

```python
@dataclass(frozen=True)
class RunConfig:
    goal: str
    run_id: str
    max_iterations: int
    metadata: dict[str, str]
    tags: list[str]

class RunCoordinator:
    def run(self, initial: RuntimeInitialState) -> dict[str, Any]: ...
    def plan_iteration(self) -> AgentPlan: ...
    def execute_action(self, action: AgentAction) -> AgentObservation: ...
    def apply_control(self) -> None: ...
    def finish(self) -> dict[str, Any]: ...
```

Move the current loop, event/progress ownership, hooks, cancellation, steering,
observations, replanning, final answer, and result assembly together. Graph nodes
create or invoke the same coordinator; do not duplicate default tools/policy or
delegate setup.

- [ ] **Step 4: Run the complete runtime suite**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime.py tests/test_runtime_approval.py \
  tests/test_runtime_hooks.py tests/test_runtime_presentation.py \
  tests/test_runtime_steps.py tests/test_runtime_module_boundaries.py
.venv/bin/python -m ruff check src/kagent/runtime tests/test_runtime.py
```

Expected: identical statuses, events, observations, approvals, control behavior,
streamed answers, guardrails, timing, and traces.

- [ ] **Step 5: Commit**

```bash
git add src/kagent/runtime/agent.py src/kagent/runtime/run_coordinator.py \
  src/kagent/runtime/action_graph.py tests/test_runtime.py \
  tests/test_runtime_module_boundaries.py
git commit -m "refactor(runtime): isolate one run coordinator"
```

### Task 10: Group private tool Implementation behind one facade

**Files:**

- Create: `src/kagent/runtime/_tools/__init__.py`
- Create: `src/kagent/runtime/_tools/contract.py`
- Create: `src/kagent/runtime/_tools/files.py`
- Create: `src/kagent/runtime/_tools/workspace.py`
- Create: `src/kagent/runtime/_tools/effects.py`
- Create: `src/kagent/runtime/_tools/structured.py`
- Create: `src/kagent/runtime/_tools/skills.py`
- Modify: `src/kagent/runtime/tools.py`
- Create: `tests/test_runtime_tool_contract.py`
- Create: `tests/test_runtime_tool_files.py`
- Create: `tests/test_runtime_tool_workspace.py`
- Create: `tests/test_runtime_tool_effects.py`
- Create: `tests/test_runtime_tool_structured.py`
- Create: `tests/test_runtime_tool_skills.py`
- Delete: `tests/test_runtime_tools.py`
- Modify: `tests/test_runtime_module_boundaries.py`

- [ ] **Step 1: Lock the facade and private dependency direction**

Add boundary tests that import every supported tool Interface from the facade,
scan production imports, and reject private-group imports outside the facade:

```python
from kagent.runtime.tools import (
    RuntimeToolSpec,
    default_runtime_tools,
    execute_runtime_tool,
    registered_runtime_tool_metadata,
    runtime_tool_metadata,
)

assert RuntimeToolSpec.__name__ == "RuntimeToolSpec"
assert callable(default_runtime_tools)
assert callable(execute_runtime_tool)
```

Move existing behavior cases into the six domain test Modules, but keep every
test import pointed at `kagent.runtime.tools`. Do not test private groups
directly or create one test file per tool.

- [ ] **Step 2: Run the boundary tests and verify the monolith fails them**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_module_boundaries.py \
  tests/test_runtime_tool_contract.py
```

Expected: FAIL because `_tools.contract` and the private group ownership do not
exist yet.

- [ ] **Step 3: Move the execution contract first**

Move `RuntimeToolSpec`, schema validation, timeout execution, observation
shaping, and structured errors to `_tools/contract.py`. Preserve the facade
signature exactly:

```python
def execute_runtime_tool(
    registry: dict[str, RuntimeToolSpec],
    tool_name: str,
    input_payload: dict[str, Any],
    *,
    action_id: str = "",
) -> AgentObservation: ...
```

`runtime/tools.py` explicitly re-exports the contract and delegates registry
assembly. Runtime, CLI, and tests continue to import only the facade. Approval
policy remains at the action-execution boundary; the tool contract runs only
after that gate and must not create a second authorization path.

- [ ] **Step 4: Move schemas and handlers together by domain**

Each group exposes one `build_*_tools(...) -> dict[str, RuntimeToolSpec]`
factory to the facade:

- `files.py`: `read_file`, `list_files`, patch apply/history/revert, and patch parsing.
- `workspace.py`: versioned workspace read/write/list/history/diff/restore/search.
- `effects.py`: shell, HTTP, URL, and macOS application effects plus their safety checks.
- `structured.py`: note, artifact, decision matrix, transform, rubric, and task state.
- `skills.py`: skill list/get and bounded delegation.

Keep `RuntimeWorkspace`, sandbox, checkpoint store, file transaction, and skill
registry as deep supporting Modules. The facade merges group dictionaries and
rejects duplicate names; it does not become a second registry implementation.

- [ ] **Step 5: Prove behavior and absence of the old monolith**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_tool_*.py \
  tests/test_runtime.py tests/test_runtime_task_state.py tests/test_runtime_skills.py \
  tests/test_runtime_module_boundaries.py
.venv/bin/python -m ruff check src/kagent/runtime tests
rg -n 'runtime\._tools' src/kagent --glob '*.py' \
  --glob '!src/kagent/runtime/tools.py' \
  --glob '!src/kagent/runtime/_tools/**' && exit 1 || true
```

Expected: all tool, policy, approval, timeout, redaction, patch, network, shell,
workspace, skill, and delegation cases pass through the public facade; no
production caller bypasses it.

- [ ] **Step 6: Commit**

```bash
git add -A src/kagent/runtime tests
git commit -m "refactor(tools): group private tool implementation"
```

### Task 11: Deepen provider, user-state, and patch-checkpoint ownership

**Files:**

- Create: `src/kagent/providers/_llm/__init__.py`
- Create: `src/kagent/providers/_llm/config.py`
- Create: `src/kagent/providers/_llm/openai_compatible.py`
- Modify: `src/kagent/providers/llm.py`
- Modify: `src/kagent/utils/paths.py`
- Modify: `src/kagent/cli/memory.py`
- Modify: `src/kagent/cli/pending_approval.py`
- Modify: `src/kagent/runtime/patch_checkpoints.py`
- Delete: `src/kagent/runtime/checkpoint_storage.py`
- Modify: `tests/test_llm_provider.py`
- Modify: `tests/test_paths.py`
- Modify: `tests/test_patch_checkpoints.py`
- Modify: `tests/test_runtime_tool_files.py`
- Modify: `tests/test_runtime_module_boundaries.py`

- [ ] **Step 1: Add facade, location, and deletion tests**

Assert all current provider names still import from `kagent.providers.llm` and
production callers do not import `_llm`. Add location tests for the new final
path operations:

```python
assert kagent_config_path("provider.json", env) == root / "config" / "provider.json"
assert kagent_state_path("history", env) == root / "state" / "history"
```

The tests must prove migration runs before a default path is returned, explicit
provider/history/approval/checkpoint overrides skip migration, and
`checkpoint_storage.py` no longer exists.

- [ ] **Step 2: Run focused tests and verify the missing ownership**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_llm_provider.py tests/test_paths.py \
  tests/test_patch_checkpoints.py tests/test_runtime_module_boundaries.py
```

Expected: FAIL on missing `kagent_config_path`, `kagent_state_path`, private
provider Modules, or the still-present checkpoint storage Seam.

- [ ] **Step 3: Hide migrate-then-resolve inside final path operations**

Add these narrow operations to `utils/paths.py`:

```python
def kagent_config_path(
    relative_path: str | Path,
    env: Mapping[str, str] | None = None,
) -> Path: ...

def kagent_state_path(
    relative_path: str | Path,
    env: Mapping[str, str] | None = None,
) -> Path: ...
```

Both validate a strictly relative path, call migration, then resolve beneath
the matching directory. Keep the security-heavy migration Implementation in
`paths.py`. Provider config, session memory, pending approval, and patch
checkpoint defaults call these operations and stop importing or sequencing
`migrate_legacy_kagent_state` themselves. Explicit caller overrides retain
their current bypass behavior.

- [ ] **Step 4: Split provider config from transport behind the facade**

Move provider kinds/config, precedence, path persistence, setup options, and
display metadata to `_llm/config.py`. Move `OpenAICompatibleProvider`, stream
decoding, retry/backoff, diagnostics, and redacted HTTP errors to
`_llm/openai_compatible.py`. Keep fake providers and explicit re-exports in
`providers/llm.py`, including the existing `build_llm_provider` Interface.

Replace tests that monkeypatch facade Implementation names with observable
facade behavior using temporary config files or injected `urlopen`; do not
create a second provider API for tests.

- [ ] **Step 5: Absorb the single-caller checkpoint storage Seam**

Move checkpoint ID validation, secure layout, atomic writes, signed manifest,
signing key, HMAC validation, and cleanup into private methods owned by
`PatchCheckpointStore`. Preserve `file_transaction.py` because it owns the
separate multi-file commit/rollback invariant. Rewrite tamper and race tests to
create state through `PatchCheckpointStore`, mutate the resulting durable
artifact, and observe rejection through the store; delete direct imports of
`checkpoint_storage` and then delete the Module.

- [ ] **Step 6: Run provider, path, and checkpoint security suites**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_llm_provider.py tests/test_paths.py \
  tests/test_pending_approval.py tests/test_cli.py tests/test_patch_checkpoints.py \
  tests/test_runtime_tool_files.py tests/test_runtime_module_boundaries.py
.venv/bin/python -m ruff check src/kagent/providers src/kagent/utils \
  src/kagent/cli src/kagent/runtime/patch_checkpoints.py tests
rg -n 'checkpoint_storage|migrate_legacy_kagent_state' \
  src/kagent/providers src/kagent/cli src/kagent/runtime/patch_checkpoints.py \
  && exit 1 || true
```

Expected: provider API and error text remain stable; migration, symlink, mode,
tamper, traversal, atomicity, and rollback tests pass; callers no longer own
migration order and the obsolete checkpoint Module has no references.

- [ ] **Step 7: Commit**

```bash
git add -A src/kagent/providers src/kagent/utils src/kagent/cli \
  src/kagent/runtime tests
git commit -m "refactor(core): deepen provider and durable state modules"
```

### Task 12: Make the final source tree teach the call path and verify delivery

**Files:**

- Modify: important Modules created or changed in Tasks 1-11
- Modify: `docs/project-structure.md`
- Modify: `tests/test_runtime_module_boundaries.py`
- Modify: `tests/test_npm_package.py`

- [ ] **Step 1: Audit the learner path from entrypoint to tool handler**

Read in order without consulting generated JavaScript:

```text
npm/bin/kagent.js -> launcher.ts -> ink-runner.tsx -> App.tsx
-> runtime-client.ts -> cli/stdio_runtime.py -> cli/runtime_session.py
-> runtime/agent.py -> runtime/run_coordinator.py -> runtime/action_graph.py
-> runtime/tools.py -> runtime/_tools/<domain>.py
```

At every jump, verify the current Module exposes one named Interface, imports
point inward, and does not require a learner to know a sibling's private state.
Inline a helper or remove a pass-through file when its deletion would not leak
knowledge into multiple callers. Do not split the already-deep runtime client,
update manager, workspace, sandbox, action graph, checkpoint state,
file-transaction, or operations Modules.

- [ ] **Step 2: Add only comments that carry missing knowledge**

Add concise Module headers to important entry, Adapter, state-machine, facade,
and private-group Modules. Each header states purpose, public Interface, call
direction, and one key invariant when applicable. Add local comments only for:

- Interaction modes and state transitions whose reason is not visible in type names.
- Runtime session phases and approval restart semantics.
- LangGraph node/edge and checkpoint-handoff reasons.
- Security boundaries such as symlink/race rejection, redaction, approval, and no replay.

Delete stale, duplicated, or syntax-narrating comments. Comments must not
repeat assignments, types, or function names in prose.

- [ ] **Step 3: Enforce the final source direction and package ownership**

Extend boundary/package tests to assert:

- State Modules never import Ink views.
- Only `App.tsx` executes Interaction effects.
- Only the runtime client owns the Python child/JSONL transport on Node.
- `stdio_runtime.py` contains transport but no session lifecycle classes.
- Runtime/CLI code imports tool and provider facades, never private groups.
- Generated `npm/lib/python-runner.js` is reproducible from TypeScript source.
- Deleted Modules and stale names (`ui-components`, `runtime.types`,
  `checkpoint_storage`, `legacy` fallback) have no production references.

Run the boundary checks first and repair ownership instead of weakening an
assertion:

```bash
.venv/bin/python -m pytest -q tests/test_runtime_module_boundaries.py \
  tests/test_npm_package.py
npm run check
```

- [ ] **Step 4: Update the maintainer map to match, not compensate for, source**

Update `docs/project-structure.md` after code ownership is final. Replace the
old authored-JavaScript exception, App/session/runtime monolith descriptions,
obsolete checkpoint storage entry, and completed “deepening candidates” with
the real source tree and one directional reading path. Remove references to
scripts or Modules that no longer exist. Keep this as a map; do not add a
tutorial that duplicates code comments.

- [ ] **Step 5: Run the complete repository and package gates**

Run:

```bash
env NPM_CONFIG_CACHE=/private/tmp/kagent-npm-check-cache \
    KAGENT_HOME=/private/tmp/kagent-run-checks-home \
    scripts/run_checks.sh
npm pack --dry-run --json --cache /private/tmp/kagent-npm-release-cache
git diff --check
```

Inspect the npm manifest: it contains the bin, compiled `npm/lib`, Python
package, README, and metadata; it does not contain TypeScript source, tests,
worktree files, caches, secrets, or a second CLI/runtime. Confirm the complete
gate did not regenerate an uncommitted source change.

- [ ] **Step 6: Final review and delivery commit**

Review the diff for unchanged public signatures, protocol/event/error names,
approval and cancellation behavior, generated/source ownership, and comment
quality. Then commit and push the implementation branch:

```bash
git add docs/project-structure.md tests/test_runtime_module_boundaries.py \
  tests/test_npm_package.py npm/src src/kagent
git commit -m "refactor(core): make the CLI runtime learner-readable"
git push origin refactor/cli-core-simplification
```

Expected: the PR contains small behavior-preserving commits, plus the steering
bug fix, and is ready for review. Do not merge the PR or clean the dirty main
checkout as part of this plan.
