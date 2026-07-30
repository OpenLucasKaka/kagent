# Kagent domain context

Kagent is a local CLI agent. Ink owns the interactive terminal, Python owns the
LangGraph runtime, and JSONL connects the two processes.

## Core terms

- **Launcher**: the Node entry that selects update, interactive Ink, or Python
  one-shot execution.
- **Interaction**: the pure terminal state machine that interprets normalized
  input and produces state plus effect intents.
- **Runtime client**: the Node JSONL Adapter that owns the Python child process.
- **Runtime session**: the Python state machine for run, control, approval,
  provider, memory, and command lifecycles.
- **Plan**: a validated set of actions, dependencies, and optional final answer.
- **Run coordinator**: the private Python owner of one plan-act-observe-replan
  execution and its mutable state.
- **Tool facade**: the stable runtime Interface for tool registration, metadata,
  validation, policy dispatch, and execution.
- **Tool group**: a private set of related tool schemas and handlers stored
  together by domain.
- **Checkpoint handoff**: the private, secret-safe transition between planned,
  prepared, and executing action phases.
- **Provider Adapter**: a fake or OpenAI-compatible implementation used by the
  runtime through the provider Interface.

## Product invariants

- Ink is the only interactive terminal UI.
- Python is the only LangGraph and tool-execution runtime.
- `kagent "goal"` remains a non-interactive one-shot path.
- Interactive requests and events cross one JSON object per line over JSONL.
- `run_runtime_agent` remains the shared public Python runtime Interface.
- Risky local effects remain policy- and approval-gated.
- Existing workspace, state, checkpoint, cancellation, steering, and provider
  behavior remains compatible unless a regression test proves a bug.
