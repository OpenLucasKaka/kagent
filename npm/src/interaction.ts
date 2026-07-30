/**
 * Pure terminal interaction state machine.
 *
 * App supplies the current UI snapshot and executes returned effects. This
 * Module never calls React, Ink, the Python runtime, or the terminal.
 */
import {
  commandCompletion,
  moveCommandSelection,
  type CommandMenuState,
} from "./commands";
import {
  createEditorState,
  deleteAtCursor,
  deleteBeforeCursor,
  editorVisualLineCount,
  insertInput,
  moveCursor,
  moveCursorToEnd,
  moveCursorToStart,
  moveCursorVertical,
  navigateHistory,
  splitGraphemes,
  submitInput,
  type EditorState,
} from "./editor";
import {
  isInputStage,
  providerSetupReducer,
  type ProviderSetupState,
} from "./provider-setup";
import { resolveApprovalInput, type ApprovalChoice } from "./approval-choice";
import type { AgentStatus } from "./app-state";
import type { TerminalKey } from "./terminal-input";

export type InteractionState = {
  status: AgentStatus;
  editor: EditorState;
  submitPending: boolean;
  selectedCommand: string | null;
  commandMenu: CommandMenuState | null;
  hasActivity: boolean;
  approvalActionId: string | null;
  approvalChoice: ApprovalChoice;
  showApprovalDetails: boolean;
  setup: ProviderSetupState | null;
  promptColumns: number;
};

export type InteractionEvent = {
  type: "input";
  value: string;
  key: Partial<TerminalKey>;
};

export type InteractionEffect =
  | { type: "run"; goal: string }
  | { type: "command"; command: string }
  | { type: "steer"; instruction: string }
  | { type: "cancel"; label?: string }
  | { type: "approval"; actionId: string; approved: boolean }
  | { type: "toggle_activity" }
  | { type: "toggle_latest_result" }
  | { type: "page"; direction: "older" | "newer" }
  | { type: "exit" };

export type InteractionResult = {
  state: InteractionState;
  effects: InteractionEffect[];
};

export function createInteractionState(
  overrides: {
    status?: AgentStatus;
    editorValue?: string;
    approvalActionId?: string;
  } = {},
): InteractionState {
  const editor = createEditorState();
  const editorValue = overrides.editorValue ?? "";
  return {
    status: overrides.status ?? "idle",
    editor: {
      ...editor,
      value: editorValue,
      cursor: splitGraphemes(editorValue).length,
    },
    submitPending: false,
    selectedCommand: null,
    commandMenu: null,
    hasActivity: false,
    approvalActionId: overrides.approvalActionId ?? null,
    approvalChoice: "deny",
    showApprovalDetails: false,
    setup: null,
    promptColumns: 80,
  };
}

export function reduceInteraction(
  state: InteractionState,
  event: InteractionEvent,
): InteractionResult {
  const { value, key } = event;
  const keyName = key.name ?? "";

  if (key.ctrl && keyName === "c") {
    return reduceInterrupt(state);
  }
  if (state.setup) {
    return reduceSetupInput(state, value, key);
  }
  if (key.ctrl && keyName === "o") {
    return effect(state, {
      type: state.hasActivity ? "toggle_activity" : "toggle_latest_result",
    });
  }
  if (keyName === "pageup" || keyName === "pagedown") {
    return effect(state, {
      type: "page",
      direction: keyName === "pageup" ? "older" : "newer",
    });
  }
  if (state.status === "approval") {
    return reduceApprovalInput(state, value, keyName);
  }
  if (state.status === "cancelling") {
    return unchanged(state);
  }
  if (state.status === "thinking" && keyName === "escape") {
    return effect(state, { type: "cancel", label: "Stopping" });
  }
  if (keyName === "return" || keyName === "enter") {
    return reduceSubmit(state, key);
  }
  if (keyName === "tab" && state.commandMenu) {
    return completeCommand(state);
  }
  if (keyName === "backspace") {
    return updateEditor(state, deleteBeforeCursor(state.editor));
  }
  if (keyName === "delete") {
    return updateEditor(state, deleteAtCursor(state.editor));
  }
  if (keyName === "left") {
    return updateEditor(state, moveCursor(state.editor, -1));
  }
  if (keyName === "right") {
    return updateEditor(state, moveCursor(state.editor, 1));
  }
  if (keyName === "home" || (key.ctrl && keyName === "a")) {
    return updateEditor(state, moveCursorToStart(state.editor));
  }
  if (keyName === "end" || (key.ctrl && keyName === "e")) {
    return updateEditor(state, moveCursorToEnd(state.editor));
  }
  if (keyName === "up" || keyName === "down") {
    return reduceVerticalInput(state, keyName === "up" ? -1 : 1);
  }
  if (value && !key.ctrl && !key.meta) {
    return updateEditor(state, insertInput(state.editor, value));
  }
  return unchanged(state);
}

function reduceInterrupt(state: InteractionState): InteractionResult {
  if (state.setup) {
    if (state.setup.stage === "saving") {
      return effect(
        { ...state, setup: providerSetupReducer(state.setup, { type: "back" }) },
        { type: "cancel" },
      );
    }
    return effect(state, { type: "exit" });
  }
  if (state.status === "thinking" || state.status === "cancelling") {
    return effect(state, { type: "cancel", label: "Stopping" });
  }
  if (state.status === "approval" && state.approvalActionId) {
    return effect(
      { ...state, showApprovalDetails: false },
      { type: "approval", actionId: state.approvalActionId, approved: false },
    );
  }
  return effect(state, { type: "exit" });
}

function reduceSubmit(
  state: InteractionState,
  key: Partial<TerminalKey>,
): InteractionResult {
  if (key.shift || key.meta || key.sequence === "\n") {
    return updateEditor(state, insertInput(state.editor, "\n"));
  }
  if (state.status === "thinking") {
    const submission = submitInput(state.editor);
    return submission.value
      ? effect({ ...state, editor: submission.state, selectedCommand: null }, {
          type: "steer",
          instruction: submission.value,
        })
      : unchanged(state);
  }
  if (state.commandMenu) {
    const completion = commandCompletion(state.commandMenu);
    return completion.endsWith(" ")
      ? completeCommand(state)
      : submitGoal(state, completion);
  }
  return submitGoal(state);
}

function submitGoal(state: InteractionState, value = ""): InteractionResult {
  if (state.submitPending) {
    return unchanged(state);
  }
  const source = value
    ? { ...state.editor, value, cursor: splitGraphemes(value).length }
    : state.editor;
  const submission = submitInput(source);
  if (!submission.value) {
    return unchanged(state);
  }
  const goal = submission.value;
  if (["exit", "quit", ":q"].includes(goal.toLowerCase())) {
    return effect(state, { type: "exit" });
  }
  const next = {
    ...state,
    editor: submission.state,
    selectedCommand: null,
    submitPending: true,
  };
  return effect(
    next,
    isSessionCommandInput(goal)
      ? { type: "command", command: goal }
      : { type: "run", goal },
  );
}

function completeCommand(state: InteractionState): InteractionResult {
  if (!state.commandMenu) {
    return unchanged(state);
  }
  const value = commandCompletion(state.commandMenu);
  return updateEditor(
    { ...state, selectedCommand: null },
    {
      ...state.editor,
      value,
      cursor: splitGraphemes(value).length,
      historyIndex: null,
      draft: "",
    },
  );
}

function reduceVerticalInput(
  state: InteractionState,
  direction: -1 | 1,
): InteractionResult {
  if (state.commandMenu) {
    return unchanged({
      ...state,
      selectedCommand: moveCommandSelection(state.commandMenu, direction)
        .selectedCommand,
    });
  }
  const editor = editorVisualLineCount(state.editor.value, state.promptColumns) > 1
    ? moveCursorVertical(state.editor, direction, state.promptColumns)
    : navigateHistory(state.editor, direction);
  return updateEditor(state, editor);
}

function reduceApprovalInput(
  state: InteractionState,
  value: string,
  keyName: string,
): InteractionResult {
  if (!state.approvalActionId) {
    return unchanged(state);
  }
  const intent = resolveApprovalInput(state.approvalChoice, value, keyName);
  if (!intent) {
    return unchanged(state);
  }
  if (intent.type === "toggle_details") {
    return unchanged({
      ...state,
      showApprovalDetails: !state.showApprovalDetails,
    });
  }
  if (intent.type === "select") {
    return unchanged({ ...state, approvalChoice: intent.choice });
  }
  return effect(
    { ...state, showApprovalDetails: false },
    {
      type: "approval",
      actionId: state.approvalActionId,
      approved: intent.approved,
    },
  );
}

function reduceSetupInput(
  state: InteractionState,
  value: string,
  key: Partial<TerminalKey>,
): InteractionResult {
  const setup = state.setup;
  if (!setup || setup.stage === "saving") {
    return unchanged(state);
  }
  const keyName = key.name ?? "";
  if (keyName === "escape") {
    return setup.stage === "provider"
      ? effect(state, { type: "exit" })
      : unchanged({ ...state, setup: providerSetupReducer(setup, { type: "back" }) });
  }
  if (setup.stage === "provider") {
    if (keyName === "up" || keyName === "down") {
      return unchanged({
        ...state,
        setup: providerSetupReducer(setup, {
          type: "select",
          offset: keyName === "up" ? -1 : 1,
        }),
      });
    }
    return keyName === "return" || keyName === "enter"
      ? unchanged({
          ...state,
          setup: providerSetupReducer(setup, { type: "next" }),
        })
      : unchanged(state);
  }
  if (keyName === "return" || keyName === "enter") {
    return unchanged({
      ...state,
      setup: providerSetupReducer(setup, { type: "next" }),
    });
  }
  if (!isInputStage(setup.stage)) {
    return unchanged(state);
  }
  let editor = setup.editor;
  if (keyName === "backspace") {
    editor = deleteBeforeCursor(editor);
  } else if (keyName === "delete") {
    editor = deleteAtCursor(editor);
  } else if (keyName === "left") {
    editor = moveCursor(editor, -1);
  } else if (keyName === "right") {
    editor = moveCursor(editor, 1);
  } else if (keyName === "home" || (key.ctrl && keyName === "a")) {
    editor = moveCursorToStart(editor);
  } else if (keyName === "end" || (key.ctrl && keyName === "e")) {
    editor = moveCursorToEnd(editor);
  } else if (value && !key.ctrl && !key.meta) {
    editor = insertInput(editor, value.replace(/\n/g, " "));
  } else {
    return unchanged(state);
  }
  return unchanged({
    ...state,
    setup: providerSetupReducer(setup, { type: "edit", editor }),
  });
}

function updateEditor(
  state: InteractionState,
  editor: EditorState,
): InteractionResult {
  return unchanged({ ...state, editor });
}

function effect(
  state: InteractionState,
  value: InteractionEffect,
): InteractionResult {
  return { state, effects: [value] };
}

function unchanged(state: InteractionState): InteractionResult {
  return { state, effects: [] };
}

export function isSessionCommandInput(value: string): boolean {
  return !value.includes("\n") && value.trimStart().startsWith("/");
}
