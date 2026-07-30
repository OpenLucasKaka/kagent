import assert from "node:assert/strict";
import test from "node:test";

import {
  createInteractionState,
  reduceInteraction,
} from "./interaction";
import { createProviderSetupState } from "./provider-setup";

test("turns one idle Enter into one run effect and locks submission", () => {
  const state = createInteractionState({ editorValue: "explain the graph" });
  const first = reduceInteraction(state, {
    type: "input",
    value: "\r",
    key: { name: "return", sequence: "\r" },
  });
  const duplicate = reduceInteraction(first.state, {
    type: "input",
    value: "\r",
    key: { name: "return", sequence: "\r" },
  });

  assert.deepEqual(first.effects, [{ type: "run", goal: "explain the graph" }]);
  assert.equal(first.state.submitPending, true);
  assert.deepEqual(duplicate.effects, []);
});

test("submits editor text as steering while a run is active", () => {
  const state = createInteractionState({
    status: "thinking",
    editorValue: "use the smaller API",
  });
  const next = reduceInteraction(state, {
    type: "input",
    value: "\r",
    key: { name: "return", sequence: "\r" },
  });

  assert.deepEqual(next.effects, [
    { type: "steer", instruction: "use the smaller API" },
  ]);
  assert.equal(next.state.editor.value, "");
});

test("maps Ctrl+C to cancel only while work is active", () => {
  const next = reduceInteraction(
    createInteractionState({ status: "thinking" }),
    { type: "input", value: "\x03", key: { name: "c", ctrl: true } },
  );

  assert.deepEqual(next.effects, [{ type: "cancel", label: "Stopping" }]);
});

test("keeps approval selection and submission in the pure state machine", () => {
  const state = createInteractionState({
    status: "approval",
    approvalActionId: "step-1",
  });
  const selected = reduceInteraction(state, {
    type: "input",
    value: "",
    key: { name: "left" },
  });
  const submitted = reduceInteraction(selected.state, {
    type: "input",
    value: "\r",
    key: { name: "return", sequence: "\r" },
  });

  assert.equal(selected.state.approvalChoice, "allow");
  assert.deepEqual(submitted.effects, [
    { type: "approval", actionId: "step-1", approved: true },
  ]);
});

test("completes a command with arguments without submitting it", () => {
  const state = {
    ...createInteractionState({ editorValue: "/mo" }),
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
  const next = reduceInteraction(state, {
    type: "input",
    value: "\t",
    key: { name: "tab" },
  });

  assert.equal(next.state.editor.value, "/model ");
  assert.equal(next.state.submitPending, false);
  assert.deepEqual(next.effects, []);
});

test("moves provider setup through selection and field editing", () => {
  const setup = createProviderSetupState([{
    provider: "openai_compatible",
    label: "OpenAI compatible",
    base_url: "",
    model: "",
    api_key_required: true,
  }]);
  const state = { ...createInteractionState(), setup };
  const baseUrl = reduceInteraction(state, {
    type: "input",
    value: "\r",
    key: { name: "return" },
  });
  const edited = reduceInteraction(baseUrl.state, {
    type: "input",
    value: "https://llm.example/v1",
    key: {},
  });

  assert.equal(baseUrl.state.setup?.stage, "base_url");
  assert.equal(edited.state.setup?.editor.value, "https://llm.example/v1");
  assert.deepEqual(edited.effects, []);
});

test("uses history when the editor occupies one visual line", () => {
  const state = createInteractionState();
  state.editor = {
    ...state.editor,
    history: ["first", "second"],
  };
  const next = reduceInteraction(state, {
    type: "input",
    value: "",
    key: { name: "up" },
  });

  assert.equal(next.state.editor.value, "second");
});
