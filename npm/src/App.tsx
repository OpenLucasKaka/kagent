import type ReactNamespace from "react";

import type { ApprovalChoice } from "./approval-choice";
import {
  appRuntimeReducer,
  createAppRuntimeState,
  type AgentStatus,
  type AppRuntimeAction,
} from "./app-state";
import { updateCommandMenu } from "./commands";
import { createEditorState, type EditorState } from "./editor";
import {
  reduceInteraction,
  type InteractionEffect,
  type InteractionState,
} from "./interaction";
import {
  createRuntimeSessionClient,
  type RuntimeClientEvent,
  type RuntimeSessionClient,
} from "./runtime-client";
import { providerConfiguration } from "./provider-setup";
import {
  createTerminalInputBridge,
  type TerminalInputHandler,
  type TerminalKey,
} from "./terminal-input";
import {
  moveTranscriptViewport,
  selectTranscriptViewport,
} from "./transcript";
import {
  ApprovalPanel,
  CommandPalette,
  Header,
  MessageList,
  NarrowTerminal,
  PromptLine,
  ProviderSetupPanel,
  RuntimeActivityWorkspace,
  StatusLine,
  TERMINAL_SPINNER_FRAMES,
  TranscriptPosition,
  createPromptTerminalCursorControl,
  createTerminalLayout,
  type PromptTerminalCursorControl,
} from "./ui-components";

type InkApi = {
  Box: ReactNamespace.ElementType;
  Text: ReactNamespace.ElementType;
  useApp: () => { exit: () => void };
  useStdin: () => {
    setRawMode: (value: boolean) => void;
    internal_eventEmitter: {
      on: (event: "input", listener: (input: string | Buffer) => void) => void;
      removeListener: (event: "input", listener: (input: string | Buffer) => void) => void;
    };
  };
};

type AppProps = {
  React: typeof ReactNamespace;
  Ink: InkApi;
  runtimeSessionFactory?: typeof createRuntimeSessionClient;
  terminalCursor?: TerminalCursorController;
};

export type TerminalCursorController = {
  update: (control: PromptTerminalCursorControl | null) => void;
};

export function shouldRenderInteractivePrompt(
  status: AgentStatus,
  input = "",
): boolean {
  return status === "idle" || status === "approval" || status === "error" || input !== "";
}

export function shouldRenderSessionHeader(
  status: AgentStatus,
  transcriptEntryCount: number,
): boolean {
  return status !== "starting" && transcriptEntryCount === 0;
}

export function KagentInkApp({
  React,
  Ink,
  runtimeSessionFactory = createRuntimeSessionClient,
  terminalCursor,
}: AppProps): ReactNamespace.ReactElement {
  const { Box, Text } = Ink;
  const app = Ink.useApp();
  const { internal_eventEmitter: inputEvents, setRawMode } = Ink.useStdin();
  const [runtime] = React.useState<RuntimeSessionClient>(() => runtimeSessionFactory());
  const [editor, setEditor] = React.useState<EditorState>(createEditorState);
  const [runtimeState, setRuntimeState] = React.useState(createAppRuntimeState);
  const [transcriptOffset, setTranscriptOffset] = React.useState(0);
  const [frame, setFrame] = React.useState(0);
  const [showApprovalDetails, setShowApprovalDetails] = React.useState(false);
  const [selectedCommand, setSelectedCommand] = React.useState<string | null>(null);
  const [terminalSize, setTerminalSize] = React.useState(() => currentTerminalSize());
  const [activitySeconds, setActivitySeconds] = React.useState(0);
  const [approvalChoice, setApprovalChoice] = React.useState<ApprovalChoice>("deny");
  const { transcript, activity, status, statusText, approval, provider, setup, commandCatalog } =
    runtimeState;
  const commandMenu = updateCommandMenu(commandCatalog, editor.value, selectedCommand);
  const terminalInputHandler = React.useRef<TerminalInputHandler>(() => undefined);
  const activityStartedAt = React.useRef(Date.now());
  const submitInFlight = React.useRef(false);
  const interactionState = React.useRef<InteractionState>({
    status,
    editor,
    submitPending: false,
    selectedCommand,
    commandMenu,
    hasActivity: activity !== null,
    approvalActionId: approval?.action_id ?? null,
    approvalChoice,
    showApprovalDetails,
    setup,
    promptColumns: 80,
  });
  interactionState.current = {
    status,
    editor,
    submitPending: submitInFlight.current,
    selectedCommand,
    commandMenu,
    hasActivity: activity !== null,
    approvalActionId: approval?.action_id ?? null,
    approvalChoice,
    showApprovalDetails,
    setup,
    promptColumns: interactionState.current.promptColumns,
  };
  terminalInputHandler.current = handleTerminalInput;

  function dispatchRuntime(action: AppRuntimeAction): void {
    setRuntimeState((current) => appRuntimeReducer(current, action));
  }

  function exitApp(): void {
    terminalCursor?.update(null);
    app.exit();
  }

  React.useEffect(() => {
    const bridge = createTerminalInputBridge((input, key) => {
      terminalInputHandler.current(input, key);
    });
    const handleRawInput = (input: string | Buffer): void => bridge.write(input);
    inputEvents.on("input", handleRawInput);
    setRawMode(true);
    return () => {
      inputEvents.removeListener("input", handleRawInput);
      bridge.close();
      setRawMode(false);
    };
  }, [React, inputEvents, setRawMode]);

  React.useEffect(() => {
    const unsubscribe = runtime.subscribe(handleLifecycleEvent);
    return () => {
      unsubscribe();
      runtime.close();
    };
  }, [React, runtime]);

  React.useLayoutEffect?.(
    () => () => terminalCursor?.update(null),
    [React, terminalCursor],
  );

  React.useEffect(() => {
    const handleResize = (): void => setTerminalSize(currentTerminalSize());
    process.stdout.on("resize", handleResize);
    return () => {
      process.stdout.removeListener("resize", handleResize);
    };
  }, [React]);

  React.useEffect(() => {
    setTranscriptOffset(0);
  }, [React, transcript.nextId]);

  React.useEffect(() => {
    if (setup?.stage !== "saving") {
      return;
    }
    runtime.configureProvider(providerConfiguration(setup), handleProviderEvent);
  }, [React, runtime, setup]);

  React.useEffect(() => {
    setApprovalChoice("deny");
    setShowApprovalDetails(false);
  }, [React, approval?.action_id]);

  React.useEffect(() => {
    if (status === "idle" || status === "error") {
      submitInFlight.current = false;
    }
  }, [React, status]);

  React.useEffect(() => {
    if (
      status !== "thinking" &&
      status !== "cancelling" &&
      status !== "starting" &&
      setup?.stage !== "saving"
    ) {
      return undefined;
    }
    const timer = setInterval(() => {
      setFrame((current) => (current + 1) % TERMINAL_SPINNER_FRAMES.length);
    }, 90);
    return () => clearInterval(timer);
  }, [React, setup?.stage, status]);

  React.useEffect(() => {
    if (
      status !== "thinking" &&
      status !== "cancelling" &&
      status !== "starting" &&
      setup?.stage !== "saving"
    ) {
      setActivitySeconds(0);
      return undefined;
    }
    activityStartedAt.current = Date.now();
    setActivitySeconds(0);
    const timer = setInterval(() => {
      setActivitySeconds(
        Math.floor((Date.now() - activityStartedAt.current) / 1000),
      );
    }, 250);
    return () => clearInterval(timer);
  }, [React, setup?.stage, status]);

  function handleTerminalInput(value: string, key: TerminalKey): void {
    const promptLayout = createTerminalLayout(
      terminalSize.columns,
      terminalSize.rows,
      {
        approval: approval !== null,
        commandMenu: false,
        introVisible: transcript.entries.length === 0,
        activity,
        prompt: editor.value,
        promptCursor: editor.cursor,
      },
    );
    const result = reduceInteraction(
      {
        ...interactionState.current,
        promptColumns: promptLayout.promptColumns,
      },
      { type: "input", value, key },
    );
    interactionState.current = result.state;
    submitInFlight.current = result.state.submitPending;
    setEditor(result.state.editor);
    setSelectedCommand(result.state.selectedCommand);
    setApprovalChoice(result.state.approvalChoice);
    setShowApprovalDetails(result.state.showApprovalDetails);
    if (result.state.setup !== setup) {
      setRuntimeState((current) => ({ ...current, setup: result.state.setup }));
    }
    result.effects.forEach(applyInteractionEffect);
  }

  function applyInteractionEffect(effect: InteractionEffect): void {
    if (effect.type === "exit") {
      exitApp();
      return;
    }
    if (effect.type === "cancel") {
      runtime.cancel();
      if (effect.label) {
        dispatchRuntime({ type: "cancel_requested", label: effect.label });
      }
      return;
    }
    if (effect.type === "approval") {
      dispatchRuntime({ type: "approval_response", approved: effect.approved });
      try {
        runtime.respondToApproval(effect.actionId, effect.approved);
      } catch (error) {
        showError(errorMessage(error));
      }
      return;
    }
    if (effect.type === "toggle_activity") {
      dispatchRuntime({ type: "activity_toggle" });
      return;
    }
    if (effect.type === "toggle_latest_result") {
      dispatchRuntime({
        type: "transcript_action",
        action: { type: "toggle_latest_result" },
      });
      return;
    }
    if (effect.type === "page") {
      pageTranscript(effect.direction);
      return;
    }
    if (effect.type === "steer") {
      try {
        runtime.steer(effect.instruction);
      } catch (error) {
        showError(errorMessage(error));
      }
      return;
    }
    const command = effect.type === "command";
    const goal = command ? effect.command : effect.goal;
    dispatchRuntime({ type: "submit", text: goal, command });
    if (command) {
      runtime.command(goal, handleCommandEvent);
    } else {
      runtime.run(goal, handleRuntimeEvent);
    }
  }

  function pageTranscript(direction: "older" | "newer"): void {
    const pagingLayout = createTerminalLayout(
      terminalSize.columns,
      terminalSize.rows,
      {
        approval: approval !== null,
        commandMenu: status === "idle" && commandMenu ? commandMenu : false,
        introVisible: transcript.entries.length === 0,
        activity,
        prompt: editor.value,
        promptCursor: editor.cursor,
      },
    );
    setTranscriptOffset((current) =>
      moveTranscriptViewport(
        transcript.entries,
        {
          columns: pagingLayout.columns,
          rows: pagingLayout.rows,
          reservedRows: pagingLayout.reservedRows + (current > 0 ? 1 : 0),
        },
        current,
        direction,
      ),
    );
  }

  function handleLifecycleEvent(event: RuntimeClientEvent): void {
    dispatchRuntime({ type: "runtime_event", channel: "lifecycle", event });
  }

  function handleProviderEvent(event: RuntimeClientEvent): void {
    dispatchRuntime({ type: "runtime_event", channel: "provider", event });
  }

  function handleCommandEvent(event: RuntimeClientEvent): void {
    dispatchRuntime({ type: "runtime_event", channel: "command", event });
  }

  function handleRuntimeEvent(event: RuntimeClientEvent): void {
    dispatchRuntime({ type: "runtime_event", channel: "run", event });
  }

  function showError(message: string): void {
    dispatchRuntime({ type: "error", message });
  }

  if (setup) {
    terminalCursor?.update(null);
    const layout = createTerminalLayout(terminalSize.columns, terminalSize.rows, {
      approval: false,
      commandMenu: false,
      activity: null,
    });
    if (layout.tooNarrow) {
      return React.createElement(NarrowTerminal, { React, Box, Text });
    }
    return React.createElement(
      Box,
      { flexDirection: "column", paddingX: layout.horizontalPadding },
      React.createElement(Header, {
        React,
        Box,
        Text,
        compact: layout.compact,
        provider: null,
        setup: true,
        workspace: process.cwd(),
      }),
      React.createElement(ProviderSetupPanel, {
        React,
        Box,
        Text,
        frame,
        setup,
      }),
    );
  }

  const sessionHeaderVisible = shouldRenderSessionHeader(
    status,
    transcript.entries.length,
  );
  const layout = createTerminalLayout(terminalSize.columns, terminalSize.rows, {
    approval: approval
      ? { ...approval, showDetails: showApprovalDetails }
      : false,
    commandMenu: status === "idle" && commandMenu ? commandMenu : false,
    introVisible: sessionHeaderVisible,
    activity,
    prompt: editor.value,
    promptCursor: editor.cursor,
  });
  if (layout.tooNarrow) {
    terminalCursor?.update(null);
    return React.createElement(NarrowTerminal, { React, Box, Text });
  }
  const visibleTranscript = selectTranscriptViewport(
    transcript.entries,
    {
      columns: layout.columns,
      rows: layout.rows,
      reservedRows: layout.reservedRows + (transcriptOffset > 0 ? 1 : 0),
    },
    transcriptOffset,
  );
  const promptDisabled = status === "cancelling" || status === "approval";
  const promptVisible = shouldRenderInteractivePrompt(status, editor.value);
  const promptCursorControl = createPromptTerminalCursorControl({
    input: editor.value,
    cursor: editor.cursor,
    columns: layout.promptColumns,
    maxRows: layout.promptRowLimit,
    horizontalPadding: layout.horizontalPadding,
  });
  terminalCursor?.update(
    promptVisible && !promptDisabled ? promptCursorControl : null,
  );

  return React.createElement(
    Box,
    { flexDirection: "column", paddingX: layout.horizontalPadding },
    sessionHeaderVisible
      ? React.createElement(Header, {
          React,
          Box,
          Text,
          compact: layout.compact,
          provider,
          setup: false,
          workspace: process.cwd(),
        })
      : null,
    React.createElement(TranscriptPosition, {
      React,
      Text,
      newerCount: transcriptOffset,
    }),
    React.createElement(MessageList, { React, Box, Text, messages: visibleTranscript }),
    activity
      ? React.createElement(RuntimeActivityWorkspace, {
          React,
          Box,
          Text,
          activity,
          compact: layout.compact,
          frame,
          elapsedSeconds: activitySeconds,
          maxRows: layout.activityRowLimit ?? 1,
          columns: layout.columns - layout.horizontalPadding * 2,
        })
      : null,
    approval
      ? React.createElement(ApprovalPanel, {
          React,
          Box,
          Text,
          approval,
          choice: approvalChoice,
          compact: layout.compact,
          showDetails: showApprovalDetails,
        })
      : null,
    activity
      ? null
      : React.createElement(StatusLine, {
          React,
          Text,
          elapsedSeconds: activitySeconds,
          frame,
          status,
          statusText,
        }),
    commandMenu && status === "idle"
      ? React.createElement(CommandPalette, {
          React,
          Box,
          Text,
          compact: layout.compact,
          limit: layout.commandLimit,
          menu: commandMenu,
        })
      : null,
    !promptVisible
      ? null
      : React.createElement(
          React.Fragment,
          null,
          React.createElement(PromptLine, {
            React,
            Box,
            Text,
            cursor: editor.cursor,
            input: editor.value,
            disabled: promptDisabled,
            columns: layout.promptColumns,
            maxRows: layout.promptRowLimit,
            imeSafe: true,
          }),
        ),
  );
}

function currentTerminalSize(): { columns: number; rows: number } {
  return {
    columns: process.stdout.columns || 80,
    rows: process.stdout.rows || 24,
  };
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export { isSessionCommandInput } from "./interaction";
