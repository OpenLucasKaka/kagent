"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.isSessionCommandInput = void 0;
exports.shouldRenderInteractivePrompt = shouldRenderInteractivePrompt;
exports.shouldRenderSessionHeader = shouldRenderSessionHeader;
exports.KagentInkApp = KagentInkApp;
const app_state_1 = require("./app-state");
const commands_1 = require("./commands");
const editor_1 = require("./editor");
const interaction_1 = require("./interaction");
const runtime_client_1 = require("./runtime-client");
const provider_setup_1 = require("./provider-setup");
const terminal_input_1 = require("./terminal-input");
const transcript_1 = require("./transcript");
const ui_components_1 = require("./ui-components");
function shouldRenderInteractivePrompt(status, input = "") {
    return status === "idle" || status === "approval" || status === "error" || input !== "";
}
function shouldRenderSessionHeader(status, transcriptEntryCount) {
    return status !== "starting" && transcriptEntryCount === 0;
}
function KagentInkApp({ React, Ink, runtimeSessionFactory = runtime_client_1.createRuntimeSessionClient, terminalCursor, }) {
    const { Box, Text } = Ink;
    const app = Ink.useApp();
    const { internal_eventEmitter: inputEvents, setRawMode } = Ink.useStdin();
    const [runtime] = React.useState(() => runtimeSessionFactory());
    const [editor, setEditor] = React.useState(editor_1.createEditorState);
    const [runtimeState, setRuntimeState] = React.useState(app_state_1.createAppRuntimeState);
    const [transcriptOffset, setTranscriptOffset] = React.useState(0);
    const [frame, setFrame] = React.useState(0);
    const [showApprovalDetails, setShowApprovalDetails] = React.useState(false);
    const [selectedCommand, setSelectedCommand] = React.useState(null);
    const [terminalSize, setTerminalSize] = React.useState(() => currentTerminalSize());
    const [activitySeconds, setActivitySeconds] = React.useState(0);
    const [approvalChoice, setApprovalChoice] = React.useState("deny");
    const { transcript, activity, status, statusText, approval, provider, setup, commandCatalog } = runtimeState;
    const commandMenu = (0, commands_1.updateCommandMenu)(commandCatalog, editor.value, selectedCommand);
    const terminalInputHandler = React.useRef(() => undefined);
    const activityStartedAt = React.useRef(Date.now());
    const submitInFlight = React.useRef(false);
    const interactionState = React.useRef({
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
    function dispatchRuntime(action) {
        setRuntimeState((current) => (0, app_state_1.appRuntimeReducer)(current, action));
    }
    function exitApp() {
        terminalCursor?.update(null);
        app.exit();
    }
    React.useEffect(() => {
        const bridge = (0, terminal_input_1.createTerminalInputBridge)((input, key) => {
            terminalInputHandler.current(input, key);
        });
        const handleRawInput = (input) => bridge.write(input);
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
    React.useLayoutEffect?.(() => () => terminalCursor?.update(null), [React, terminalCursor]);
    React.useEffect(() => {
        const handleResize = () => setTerminalSize(currentTerminalSize());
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
        runtime.configureProvider((0, provider_setup_1.providerConfiguration)(setup), handleProviderEvent);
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
        if (status !== "thinking" &&
            status !== "cancelling" &&
            status !== "starting" &&
            setup?.stage !== "saving") {
            return undefined;
        }
        const timer = setInterval(() => {
            setFrame((current) => (current + 1) % ui_components_1.TERMINAL_SPINNER_FRAMES.length);
        }, 90);
        return () => clearInterval(timer);
    }, [React, setup?.stage, status]);
    React.useEffect(() => {
        if (status !== "thinking" &&
            status !== "cancelling" &&
            status !== "starting" &&
            setup?.stage !== "saving") {
            setActivitySeconds(0);
            return undefined;
        }
        activityStartedAt.current = Date.now();
        setActivitySeconds(0);
        const timer = setInterval(() => {
            setActivitySeconds(Math.floor((Date.now() - activityStartedAt.current) / 1000));
        }, 250);
        return () => clearInterval(timer);
    }, [React, setup?.stage, status]);
    function handleTerminalInput(value, key) {
        const promptLayout = (0, ui_components_1.createTerminalLayout)(terminalSize.columns, terminalSize.rows, {
            approval: approval !== null,
            commandMenu: false,
            introVisible: transcript.entries.length === 0,
            activity,
            prompt: editor.value,
            promptCursor: editor.cursor,
        });
        const result = (0, interaction_1.reduceInteraction)({
            ...interactionState.current,
            promptColumns: promptLayout.promptColumns,
        }, { type: "input", value, key });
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
    function applyInteractionEffect(effect) {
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
            }
            catch (error) {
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
            }
            catch (error) {
                showError(errorMessage(error));
            }
            return;
        }
        const command = effect.type === "command";
        const goal = command ? effect.command : effect.goal;
        dispatchRuntime({ type: "submit", text: goal, command });
        if (command) {
            runtime.command(goal, handleCommandEvent);
        }
        else {
            runtime.run(goal, handleRuntimeEvent);
        }
    }
    function pageTranscript(direction) {
        const pagingLayout = (0, ui_components_1.createTerminalLayout)(terminalSize.columns, terminalSize.rows, {
            approval: approval !== null,
            commandMenu: status === "idle" && commandMenu ? commandMenu : false,
            introVisible: transcript.entries.length === 0,
            activity,
            prompt: editor.value,
            promptCursor: editor.cursor,
        });
        setTranscriptOffset((current) => (0, transcript_1.moveTranscriptViewport)(transcript.entries, {
            columns: pagingLayout.columns,
            rows: pagingLayout.rows,
            reservedRows: pagingLayout.reservedRows + (current > 0 ? 1 : 0),
        }, current, direction));
    }
    function handleLifecycleEvent(event) {
        dispatchRuntime({ type: "runtime_event", channel: "lifecycle", event });
    }
    function handleProviderEvent(event) {
        dispatchRuntime({ type: "runtime_event", channel: "provider", event });
    }
    function handleCommandEvent(event) {
        dispatchRuntime({ type: "runtime_event", channel: "command", event });
    }
    function handleRuntimeEvent(event) {
        dispatchRuntime({ type: "runtime_event", channel: "run", event });
    }
    function showError(message) {
        dispatchRuntime({ type: "error", message });
    }
    if (setup) {
        terminalCursor?.update(null);
        const layout = (0, ui_components_1.createTerminalLayout)(terminalSize.columns, terminalSize.rows, {
            approval: false,
            commandMenu: false,
            activity: null,
        });
        if (layout.tooNarrow) {
            return React.createElement(ui_components_1.NarrowTerminal, { React, Box, Text });
        }
        return React.createElement(Box, { flexDirection: "column", paddingX: layout.horizontalPadding }, React.createElement(ui_components_1.Header, {
            React,
            Box,
            Text,
            compact: layout.compact,
            provider: null,
            setup: true,
            workspace: process.cwd(),
        }), React.createElement(ui_components_1.ProviderSetupPanel, {
            React,
            Box,
            Text,
            frame,
            setup,
        }));
    }
    const sessionHeaderVisible = shouldRenderSessionHeader(status, transcript.entries.length);
    const layout = (0, ui_components_1.createTerminalLayout)(terminalSize.columns, terminalSize.rows, {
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
        return React.createElement(ui_components_1.NarrowTerminal, { React, Box, Text });
    }
    const visibleTranscript = (0, transcript_1.selectTranscriptViewport)(transcript.entries, {
        columns: layout.columns,
        rows: layout.rows,
        reservedRows: layout.reservedRows + (transcriptOffset > 0 ? 1 : 0),
    }, transcriptOffset);
    const promptDisabled = status === "cancelling" || status === "approval";
    const promptVisible = shouldRenderInteractivePrompt(status, editor.value);
    const promptCursorControl = (0, ui_components_1.createPromptTerminalCursorControl)({
        input: editor.value,
        cursor: editor.cursor,
        columns: layout.promptColumns,
        maxRows: layout.promptRowLimit,
        horizontalPadding: layout.horizontalPadding,
    });
    terminalCursor?.update(promptVisible && !promptDisabled ? promptCursorControl : null);
    return React.createElement(Box, { flexDirection: "column", paddingX: layout.horizontalPadding }, sessionHeaderVisible
        ? React.createElement(ui_components_1.Header, {
            React,
            Box,
            Text,
            compact: layout.compact,
            provider,
            setup: false,
            workspace: process.cwd(),
        })
        : null, React.createElement(ui_components_1.TranscriptPosition, {
        React,
        Text,
        newerCount: transcriptOffset,
    }), React.createElement(ui_components_1.MessageList, { React, Box, Text, messages: visibleTranscript }), activity
        ? React.createElement(ui_components_1.RuntimeActivityWorkspace, {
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
        : null, approval
        ? React.createElement(ui_components_1.ApprovalPanel, {
            React,
            Box,
            Text,
            approval,
            choice: approvalChoice,
            compact: layout.compact,
            showDetails: showApprovalDetails,
        })
        : null, activity
        ? null
        : React.createElement(ui_components_1.StatusLine, {
            React,
            Text,
            elapsedSeconds: activitySeconds,
            frame,
            status,
            statusText,
        }), commandMenu && status === "idle"
        ? React.createElement(ui_components_1.CommandPalette, {
            React,
            Box,
            Text,
            compact: layout.compact,
            limit: layout.commandLimit,
            menu: commandMenu,
        })
        : null, !promptVisible
        ? null
        : React.createElement(React.Fragment, null, React.createElement(ui_components_1.PromptLine, {
            React,
            Box,
            Text,
            cursor: editor.cursor,
            input: editor.value,
            disabled: promptDisabled,
            columns: layout.promptColumns,
            maxRows: layout.promptRowLimit,
            imeSafe: true,
        })));
}
function currentTerminalSize() {
    return {
        columns: process.stdout.columns || 80,
        rows: process.stdout.rows || 24,
    };
}
function errorMessage(error) {
    return error instanceof Error ? error.message : String(error);
}
var interaction_2 = require("./interaction");
Object.defineProperty(exports, "isSessionCommandInput", { enumerable: true, get: function () { return interaction_2.isSessionCommandInput; } });
