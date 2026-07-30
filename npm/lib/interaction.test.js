"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
const strict_1 = __importDefault(require("node:assert/strict"));
const node_test_1 = __importDefault(require("node:test"));
const interaction_1 = require("./interaction");
const provider_setup_1 = require("./provider-setup");
(0, node_test_1.default)("turns one idle Enter into one run effect and locks submission", () => {
    const state = (0, interaction_1.createInteractionState)({ editorValue: "explain the graph" });
    const first = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "\r",
        key: { name: "return", sequence: "\r" },
    });
    const duplicate = (0, interaction_1.reduceInteraction)(first.state, {
        type: "input",
        value: "\r",
        key: { name: "return", sequence: "\r" },
    });
    strict_1.default.deepEqual(first.effects, [{ type: "run", goal: "explain the graph" }]);
    strict_1.default.equal(first.state.submitPending, true);
    strict_1.default.deepEqual(duplicate.effects, []);
});
(0, node_test_1.default)("submits editor text as steering while a run is active", () => {
    const state = (0, interaction_1.createInteractionState)({
        status: "thinking",
        editorValue: "use the smaller API",
    });
    const next = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "\r",
        key: { name: "return", sequence: "\r" },
    });
    strict_1.default.deepEqual(next.effects, [
        { type: "steer", instruction: "use the smaller API" },
    ]);
    strict_1.default.equal(next.state.editor.value, "");
});
(0, node_test_1.default)("maps Ctrl+C to cancel only while work is active", () => {
    const next = (0, interaction_1.reduceInteraction)((0, interaction_1.createInteractionState)({ status: "thinking" }), { type: "input", value: "\x03", key: { name: "c", ctrl: true } });
    strict_1.default.deepEqual(next.effects, [{ type: "cancel", label: "Stopping" }]);
});
(0, node_test_1.default)("keeps approval selection and submission in the pure state machine", () => {
    const state = (0, interaction_1.createInteractionState)({
        status: "approval",
        approvalActionId: "step-1",
    });
    const selected = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "",
        key: { name: "left" },
    });
    const submitted = (0, interaction_1.reduceInteraction)(selected.state, {
        type: "input",
        value: "\r",
        key: { name: "return", sequence: "\r" },
    });
    strict_1.default.equal(selected.state.approvalChoice, "allow");
    strict_1.default.deepEqual(submitted.effects, [
        { type: "approval", actionId: "step-1", approved: true },
    ]);
});
(0, node_test_1.default)("completes a command with arguments without submitting it", () => {
    const state = {
        ...(0, interaction_1.createInteractionState)({ editorValue: "/mo" }),
        commandMenu: {
            query: "/mo",
            options: [{
                    command: "/model set",
                    aliases: [],
                    description: "Choose a model",
                }],
            selectedIndex: 0,
            selectedCommand: "/model set",
        },
    };
    const next = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "\t",
        key: { name: "tab" },
    });
    strict_1.default.equal(next.state.editor.value, "/model ");
    strict_1.default.equal(next.state.submitPending, false);
    strict_1.default.deepEqual(next.effects, []);
});
(0, node_test_1.default)("moves provider setup through selection and field editing", () => {
    const setup = (0, provider_setup_1.createProviderSetupState)([{
            provider: "openai_compatible",
            label: "OpenAI compatible",
            base_url: "",
            model: "",
            api_key_required: true,
        }]);
    const state = { ...(0, interaction_1.createInteractionState)(), setup };
    const baseUrl = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "\r",
        key: { name: "return" },
    });
    const edited = (0, interaction_1.reduceInteraction)(baseUrl.state, {
        type: "input",
        value: "https://llm.example/v1",
        key: {},
    });
    strict_1.default.equal(baseUrl.state.setup?.stage, "base_url");
    strict_1.default.equal(edited.state.setup?.editor.value, "https://llm.example/v1");
    strict_1.default.deepEqual(edited.effects, []);
});
(0, node_test_1.default)("uses history when the editor occupies one visual line", () => {
    const state = (0, interaction_1.createInteractionState)();
    state.editor = {
        ...state.editor,
        history: ["first", "second"],
    };
    const next = (0, interaction_1.reduceInteraction)(state, {
        type: "input",
        value: "",
        key: { name: "up" },
    });
    strict_1.default.equal(next.state.editor.value, "second");
});
