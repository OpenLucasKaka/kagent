"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.createInteractionState = createInteractionState;
exports.reduceInteraction = reduceInteraction;
exports.isSessionCommandInput = isSessionCommandInput;
/**
 * Pure terminal interaction state machine.
 *
 * App supplies the current UI snapshot and executes returned effects. This
 * Module never calls React, Ink, the Python runtime, or the terminal.
 */
const commands_1 = require("./commands");
const editor_1 = require("./editor");
const provider_setup_1 = require("./provider-setup");
const approval_choice_1 = require("./approval-choice");
function createInteractionState(overrides = {}) {
    const editor = (0, editor_1.createEditorState)();
    const editorValue = overrides.editorValue ?? "";
    return {
        status: overrides.status ?? "idle",
        editor: {
            ...editor,
            value: editorValue,
            cursor: (0, editor_1.splitGraphemes)(editorValue).length,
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
function reduceInteraction(state, event) {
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
        return updateEditor(state, (0, editor_1.deleteBeforeCursor)(state.editor));
    }
    if (keyName === "delete") {
        return updateEditor(state, (0, editor_1.deleteAtCursor)(state.editor));
    }
    if (keyName === "left") {
        return updateEditor(state, (0, editor_1.moveCursor)(state.editor, -1));
    }
    if (keyName === "right") {
        return updateEditor(state, (0, editor_1.moveCursor)(state.editor, 1));
    }
    if (keyName === "home" || (key.ctrl && keyName === "a")) {
        return updateEditor(state, (0, editor_1.moveCursorToStart)(state.editor));
    }
    if (keyName === "end" || (key.ctrl && keyName === "e")) {
        return updateEditor(state, (0, editor_1.moveCursorToEnd)(state.editor));
    }
    if (keyName === "up" || keyName === "down") {
        return reduceVerticalInput(state, keyName === "up" ? -1 : 1);
    }
    if (value && !key.ctrl && !key.meta) {
        return updateEditor(state, (0, editor_1.insertInput)(state.editor, value));
    }
    return unchanged(state);
}
function reduceInterrupt(state) {
    if (state.setup) {
        if (state.setup.stage === "saving") {
            return effect({ ...state, setup: (0, provider_setup_1.providerSetupReducer)(state.setup, { type: "back" }) }, { type: "cancel" });
        }
        return effect(state, { type: "exit" });
    }
    if (state.status === "thinking" || state.status === "cancelling") {
        return effect(state, { type: "cancel", label: "Stopping" });
    }
    if (state.status === "approval" && state.approvalActionId) {
        return effect({ ...state, showApprovalDetails: false }, { type: "approval", actionId: state.approvalActionId, approved: false });
    }
    return effect(state, { type: "exit" });
}
function reduceSubmit(state, key) {
    if (key.shift || key.meta || key.sequence === "\n") {
        return updateEditor(state, (0, editor_1.insertInput)(state.editor, "\n"));
    }
    if (state.status === "thinking") {
        const submission = (0, editor_1.submitInput)(state.editor);
        return submission.value
            ? effect({ ...state, editor: submission.state, selectedCommand: null }, {
                type: "steer",
                instruction: submission.value,
            })
            : unchanged(state);
    }
    if (state.commandMenu) {
        const completion = (0, commands_1.commandCompletion)(state.commandMenu);
        return completion.endsWith(" ")
            ? completeCommand(state)
            : submitGoal(state, completion);
    }
    return submitGoal(state);
}
function submitGoal(state, value = "") {
    if (state.submitPending) {
        return unchanged(state);
    }
    const source = value
        ? { ...state.editor, value, cursor: (0, editor_1.splitGraphemes)(value).length }
        : state.editor;
    const submission = (0, editor_1.submitInput)(source);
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
    return effect(next, isSessionCommandInput(goal)
        ? { type: "command", command: goal }
        : { type: "run", goal });
}
function completeCommand(state) {
    if (!state.commandMenu) {
        return unchanged(state);
    }
    const value = (0, commands_1.commandCompletion)(state.commandMenu);
    return updateEditor({ ...state, selectedCommand: null }, {
        ...state.editor,
        value,
        cursor: (0, editor_1.splitGraphemes)(value).length,
        historyIndex: null,
        draft: "",
    });
}
function reduceVerticalInput(state, direction) {
    if (state.commandMenu) {
        return unchanged({
            ...state,
            selectedCommand: (0, commands_1.moveCommandSelection)(state.commandMenu, direction)
                .selectedCommand,
        });
    }
    const editor = (0, editor_1.editorVisualLineCount)(state.editor.value, state.promptColumns) > 1
        ? (0, editor_1.moveCursorVertical)(state.editor, direction, state.promptColumns)
        : (0, editor_1.navigateHistory)(state.editor, direction);
    return updateEditor(state, editor);
}
function reduceApprovalInput(state, value, keyName) {
    if (!state.approvalActionId) {
        return unchanged(state);
    }
    const intent = (0, approval_choice_1.resolveApprovalInput)(state.approvalChoice, value, keyName);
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
    return effect({ ...state, showApprovalDetails: false }, {
        type: "approval",
        actionId: state.approvalActionId,
        approved: intent.approved,
    });
}
function reduceSetupInput(state, value, key) {
    const setup = state.setup;
    if (!setup || setup.stage === "saving") {
        return unchanged(state);
    }
    const keyName = key.name ?? "";
    if (keyName === "escape") {
        return setup.stage === "provider"
            ? effect(state, { type: "exit" })
            : unchanged({ ...state, setup: (0, provider_setup_1.providerSetupReducer)(setup, { type: "back" }) });
    }
    if (setup.stage === "provider") {
        if (keyName === "up" || keyName === "down") {
            return unchanged({
                ...state,
                setup: (0, provider_setup_1.providerSetupReducer)(setup, {
                    type: "select",
                    offset: keyName === "up" ? -1 : 1,
                }),
            });
        }
        return keyName === "return" || keyName === "enter"
            ? unchanged({
                ...state,
                setup: (0, provider_setup_1.providerSetupReducer)(setup, { type: "next" }),
            })
            : unchanged(state);
    }
    if (keyName === "return" || keyName === "enter") {
        return unchanged({
            ...state,
            setup: (0, provider_setup_1.providerSetupReducer)(setup, { type: "next" }),
        });
    }
    if (!(0, provider_setup_1.isInputStage)(setup.stage)) {
        return unchanged(state);
    }
    let editor = setup.editor;
    if (keyName === "backspace") {
        editor = (0, editor_1.deleteBeforeCursor)(editor);
    }
    else if (keyName === "delete") {
        editor = (0, editor_1.deleteAtCursor)(editor);
    }
    else if (keyName === "left") {
        editor = (0, editor_1.moveCursor)(editor, -1);
    }
    else if (keyName === "right") {
        editor = (0, editor_1.moveCursor)(editor, 1);
    }
    else if (keyName === "home" || (key.ctrl && keyName === "a")) {
        editor = (0, editor_1.moveCursorToStart)(editor);
    }
    else if (keyName === "end" || (key.ctrl && keyName === "e")) {
        editor = (0, editor_1.moveCursorToEnd)(editor);
    }
    else if (value && !key.ctrl && !key.meta) {
        editor = (0, editor_1.insertInput)(editor, value.replace(/\n/g, " "));
    }
    else {
        return unchanged(state);
    }
    return unchanged({
        ...state,
        setup: (0, provider_setup_1.providerSetupReducer)(setup, { type: "edit", editor }),
    });
}
function updateEditor(state, editor) {
    return unchanged({ ...state, editor });
}
function effect(state, value) {
    return { state, effects: [value] };
}
function unchanged(state) {
    return { state, effects: [] };
}
function isSessionCommandInput(value) {
    return !value.includes("\n") && value.trimStart().startsWith("/");
}
