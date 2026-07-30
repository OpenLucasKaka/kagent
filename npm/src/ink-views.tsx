/** Bound Ink views. Domain state enters as props; terminal geometry stays pure. */
import type ReactNamespace from "react";

import type { ApprovalChoice } from "./approval-choice";
import type { RuntimeActivityState } from "./activity";
import type { AgentStatus } from "./app-state";
import type { CommandMenuState } from "./commands";
import { splitGraphemes } from "./editor";
import { maskSecret, selectedProvider, type ProviderSetupState } from "./provider-setup";
import type { ApprovalRequiredEvent, ProviderSnapshot } from "./protocol";
import {
  createPromptViewport,
  runtimeActivityPhaseLine,
  shouldRenderInkPromptCursor,
  shouldRenderPromptPlaceholder,
} from "./terminal-layout";
import { terminalGraphemeWidth, terminalSafeText } from "./terminal-text";
import { estimateTextRows } from "./terminal-width";
import type { TranscriptEntry } from "./transcript";

export const TERMINAL_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];

function NarrowTerminal({
  React,
  Box,
  Text,
}: RenderProps): ReactNamespace.ReactElement {
  return React.createElement(
    Box,
    { flexDirection: "column" },
    React.createElement(Text, { bold: true, color: "cyan" }, "kagent"),
    React.createElement(Text, { color: "gray", wrap: "wrap" }, "widen terminal"),
  );
}

function Header({
  React,
  Box,
  Text,
  compact,
  provider,
  setup,
  workspace,
}: RenderProps & {
  compact: boolean;
  provider: ProviderSnapshot | null;
  setup: boolean;
  workspace: string;
}): ReactNamespace.ReactElement {
  const providerLabel = provider?.configured
    ? `${terminalSafeText(provider.display_name)}${
        provider.model ? ` · ${terminalSafeText(provider.model)}` : ""
      }`
    : "";
  const safeWorkspace = terminalSafeText(workspace);
  if (compact) {
    const compactContext = setup ? "  setup" : ` · ${providerLabel || "local"}`;
    return React.createElement(
      Box,
      { flexDirection: "row", marginBottom: 1, flexShrink: 1 },
      React.createElement(Text, { bold: true, color: "cyan" }, "◆ kagent"),
      React.createElement(
        Text,
        { color: "gray", wrap: "truncate" },
        compactContext,
      ),
    );
  }
  const sessionLabel = [safeWorkspace, providerLabel].filter(Boolean).join(" · ") || "local session";
  return React.createElement(
    Box,
    { flexDirection: "column", marginBottom: 1 },
    React.createElement(
      Box,
      { flexDirection: "row", flexShrink: 0 },
      React.createElement(Text, { bold: true, color: "cyan" }, "◆ kagent"),
      React.createElement(Text, { color: "gray" }, setup ? "  setup" : ""),
    ),
    React.createElement(
      Text,
      { color: "gray", wrap: "truncate" },
      sessionLabel,
    ),
  );
}

function ProviderSetupPanel({
  React,
  Box,
  Text,
  frame,
  setup,
}: RenderProps & { frame: number; setup: ProviderSetupState }): ReactNamespace.ReactElement {
  const option = selectedProvider(setup);
  if (setup.stage === "provider") {
    return React.createElement(
      Box,
      { flexDirection: "column" },
      React.createElement(Text, { bold: true }, "Connect a model provider"),
      React.createElement(
        Box,
        { flexDirection: "column", marginTop: 1 },
        ...setup.options.map((candidate, index) =>
          React.createElement(
            Text,
            {
              key: candidate.provider,
              bold: index === setup.selectedIndex,
              color: index === setup.selectedIndex ? "cyan" : undefined,
            },
            `${index === setup.selectedIndex ? "›" : " "} ${candidate.label}`,
          ),
        ),
      ),
      React.createElement(Text, { color: "gray" }, "↑↓ choose  enter continue  esc quit"),
    );
  }
  if (setup.stage === "saving") {
    return React.createElement(
      Box,
      { flexDirection: "column" },
      React.createElement(Text, { bold: true }, `Connect ${option.label}`),
      React.createElement(
        Text,
        { color: "cyan" },
        `${TERMINAL_SPINNER_FRAMES[frame]} Saving settings`,
      ),
    );
  }

  const field = setupField(setup);
  const displayValue = setup.stage === "api_key" ? maskSecret(setup.editor.value) : setup.editor.value;
  return React.createElement(
    Box,
    { flexDirection: "column" },
    React.createElement(Text, { bold: true }, `Connect ${option.label}`),
    React.createElement(Text, { color: "gray", bold: true }, field.label),
    React.createElement(PromptLine, {
      React,
      Box,
      Text,
      cursor: setup.editor.cursor,
      input: displayValue,
      disabled: false,
      placeholder: field.placeholder,
      compact: true,
    }),
    setup.error ? React.createElement(Text, { color: "red", wrap: "wrap" }, setup.error) : null,
    React.createElement(Text, { color: "gray" }, "enter continue  esc back"),
  );
}

function MessageList({
  React,
  Box,
  Text,
  messages,
}: RenderProps & { messages: TranscriptEntry[] }) {
  return React.createElement(
    Box,
    { flexDirection: "column" },
    ...messages.map((message) => {
      const marker =
        message.role === "user" ? "›" : message.role === "assistant" ? "•" : message.role === "command" ? "·" : "!";
      const color =
        message.role === "user" ? "cyan" : message.role === "system" ? "red" : message.role === "command" ? "gray" : undefined;
      return React.createElement(
        Box,
        { key: message.id, flexDirection: "row", marginBottom: 1 },
        React.createElement(Text, { color, bold: message.role === "user" }, `${marker} `),
        React.createElement(
          Box,
          { flexDirection: "column", flexGrow: 1, flexShrink: 1 },
          message.title ? React.createElement(Text, { bold: true, color }, message.title) : null,
          message.detail
            ? React.createElement(Text, { color: "gray", wrap: "wrap" }, message.detail)
            : null,
          message.text
            ? React.createElement(Text, { color, wrap: "wrap" }, message.text)
            : null,
          message.expanded && message.content
            ? React.createElement(Text, { color: "gray", wrap: "wrap" }, message.content)
            : null,
        ),
      );
    }),
  );
}

function RuntimeActivityWorkspace({
  React,
  Box,
  Text,
  activity,
  compact,
  frame,
  elapsedSeconds,
  maxRows,
  columns = 80,
}: RenderProps & {
  activity: RuntimeActivityState;
  compact: boolean;
  frame: number;
  elapsedSeconds: number;
  maxRows: number;
  columns?: number;
}): ReactNamespace.ReactElement {
  const safeColumns = Math.max(4, columns);
  const elapsed = elapsedSeconds > 0 ? ` · ${elapsedSeconds}s` : "";
  const phase = runtimeActivityPhaseLine(
    activity.phase,
    elapsed,
    safeColumns,
    TERMINAL_SPINNER_FRAMES[frame],
  );
  const footer = `${activity.completedCount} completed · Ctrl+O details · Esc stop`;
  const rows = (value: string): number =>
    Math.max(1, estimateTextRows(value, safeColumns));
  const phaseRows = rows(phase);
  const footerRows = rows(footer);
  const footerVisible = phaseRows + footerRows <= maxRows;
  let contentRows = Math.max(
    0,
    maxRows - phaseRows - (footerVisible ? footerRows : 0),
  );
  const detailRows = activity.detail ? rows(activity.detail) : 0;
  const canShowDetail = detailRows > 0 && detailRows <= contentRows;
  if (canShowDetail) {
    contentRows -= detailRows;
  }
  const outcomeRows = activity.latestOutcome ? rows(activity.latestOutcome) : 0;
  const canShowOutcome = !compact && outcomeRows > 0 && outcomeRows <= contentRows;
  if (canShowOutcome) {
    contentRows -= outcomeRows;
  }
  const timeline = activity.expanded
    ? activity.timeline.slice(-2).reduceRight<RuntimeActivityState["timeline"]>(
        (visible, item) => {
          const itemRows = rows(
            [item.title, item.detail].filter(Boolean).join(" · "),
          );
          return itemRows <= contentRows
            ? (contentRows -= itemRows, [item, ...visible])
            : visible;
        },
        [],
      )
    : [];

  return React.createElement(
    Box,
    { flexDirection: "column" },
    React.createElement(
      Text,
      { color: "cyan", wrap: "wrap" },
      phase,
    ),
    canShowDetail
      ? React.createElement(
          Text,
          { color: "gray", wrap: "wrap" },
          terminalSafeText(activity.detail),
        )
      : null,
    canShowOutcome
      ? React.createElement(
          Text,
          { color: "gray", wrap: "wrap" },
          terminalSafeText(activity.latestOutcome),
        )
      : null,
    footerVisible
      ? React.createElement(
          Text,
          { color: "gray", wrap: "wrap" },
          footer,
        )
      : null,
    ...timeline.map((item, index) =>
      React.createElement(
        Text,
        { key: `${index}-${item.title}`, color: "gray", wrap: "wrap" },
        terminalSafeText([item.title, item.detail].filter(Boolean).join(" · ")),
      ),
    ),
  );
}

function TranscriptPosition({
  React,
  Text,
  newerCount,
}: RenderProps & { newerCount: number }): ReactNamespace.ReactElement | null {
  if (newerCount <= 0) {
    return null;
  }
  return React.createElement(
    Text,
    { color: "gray" },
    `History · ${newerCount} newer`,
  );
}

function ApprovalPanel({
  React,
  Box,
  Text,
  approval,
  choice,
  compact,
  showDetails,
}: RenderProps & {
  approval: ApprovalRequiredEvent;
  choice: ApprovalChoice;
  compact: boolean;
  showDetails: boolean;
}) {
  return React.createElement(
    Box,
    { flexDirection: "column", marginY: 1, paddingLeft: compact ? 0 : 2 },
    React.createElement(Text, { bold: true, color: "yellow" }, "Permission required"),
    React.createElement(Text, { wrap: "wrap" }, approval.title),
    approval.target ? React.createElement(Text, { color: "cyan", wrap: "wrap" }, approval.target) : null,
    showDetails && approval.details?.length
      ? React.createElement(
          Box,
          { flexDirection: "column", marginTop: 1 },
          ...approval.details.map((detail, index) =>
            React.createElement(
              Text,
              { key: `${index}-${detail}`, color: "cyan", wrap: "wrap" },
              `  ${detail}`,
            ),
          ),
        )
      : null,
    showDetails && approval.reason
      ? React.createElement(Text, { color: "gray", wrap: "wrap" }, approval.reason)
      : null,
    React.createElement(
      Box,
      { flexDirection: "row", marginTop: 1 },
      React.createElement(
        Text,
        { bold: choice === "allow", color: choice === "allow" ? "cyan" : "gray" },
        `${choice === "allow" ? "›" : " "} Allow once`,
      ),
      React.createElement(
        Text,
        {
          bold: choice === "deny",
          color: choice === "deny" ? "yellow" : "gray",
        },
        `${compact ? "  " : "    "}${choice === "deny" ? "›" : " "} Deny`,
      ),
    ),
    React.createElement(Text, { color: "gray" }, "←→ select · enter confirm · d details"),
  );
}

function CommandPalette({
  React,
  Box,
  Text,
  compact,
  limit,
  menu,
}: RenderProps & { compact: boolean; limit: number; menu: CommandMenuState }) {
  const visibleStart = Math.min(
    Math.max(menu.selectedIndex - limit + 1, 0),
    Math.max(menu.options.length - limit, 0),
  );
  const visibleOptions = menu.options.slice(visibleStart, visibleStart + limit);
  return React.createElement(
    Box,
    { flexDirection: "column", paddingLeft: compact ? 0 : 2, marginTop: 1 },
    ...visibleOptions.map((option, index) => {
      const selected = visibleStart + index === menu.selectedIndex;
      return React.createElement(
        Box,
        { key: option.command, flexDirection: compact ? "column" : "row" },
        React.createElement(
          Text,
          {
            bold: selected,
            color: selected ? "cyan" : "gray",
            wrap: "truncate",
          },
          `${selected ? "›" : " "} ${option.command}`,
        ),
        compact
          ? selected
            ? React.createElement(Text, { color: "gray", wrap: "wrap" }, `  ${option.description}`)
            : null
          : React.createElement(Text, { color: "gray", wrap: "truncate" }, `  ${option.description}`),
      );
    }),
    React.createElement(Text, { color: "gray" }, "↑↓ choose · tab complete · enter run"),
  );
}

function StatusLine({
  React,
  Text,
  frame,
  elapsedSeconds,
  status,
  statusText,
}: RenderProps & {
  frame: number;
  elapsedSeconds: number;
  status: AgentStatus;
  statusText: string;
}): ReactNamespace.ReactElement | null {
  if (status !== "thinking" && status !== "cancelling" && status !== "starting") {
    return null;
  }
  const label = status === "starting" ? "Starting runtime" : statusText;
  const elapsed = elapsedSeconds > 0 ? ` · ${elapsedSeconds}s` : "";
  return React.createElement(
    Text,
    { color: "cyan" },
    `${TERMINAL_SPINNER_FRAMES[frame]} ${label}${elapsed}`,
  );
}

function PromptLine({
  React,
  Box,
  Text,
  cursor,
  disabled,
  input,
  placeholder = "Ask kagent",
  compact = false,
  columns = 80,
  maxRows = 6,
  imeSafe = false,
}: RenderProps & {
  cursor: number;
  disabled: boolean;
  input: string;
  placeholder?: string;
  compact?: boolean;
  columns?: number;
  maxRows?: number;
  imeSafe?: boolean;
}) {
  const viewport = createPromptViewport(input, cursor, columns, maxRows);
  const renderPlaceholder = shouldRenderPromptPlaceholder({
    input,
    disabled,
    imeSafe,
  });
  const renderInkCursor = shouldRenderInkPromptCursor({
    input,
    disabled,
    imeSafe,
  });
  const promptContent = renderInkCursor
    ? [
        viewport.before,
        React.createElement(Text, { inverse: true, key: "cursor" }, viewport.active),
        viewport.after,
      ]
    : viewport.rendered;
  return React.createElement(
    Box,
    { flexDirection: "row", marginTop: compact ? 0 : 1, alignItems: "flex-start" },
    React.createElement(Text, { color: disabled ? "gray" : "cyan" }, "› "),
    input
      ? React.createElement(
          Text,
          { wrap: "wrap" },
          promptContent,
        )
      : React.createElement(Text, { color: "gray" }, renderPlaceholder ? placeholder : ""),
  );
}

function setupField(setup: ProviderSetupState): { label: string; placeholder: string } {
  if (setup.stage === "base_url") {
    return { label: "Base URL", placeholder: "https://api.example.com/v1" };
  }
  if (setup.stage === "model") {
    return { label: "Model", placeholder: "model-id" };
  }
  const required = selectedProvider(setup).api_key_required;
  return {
    label: required ? "API key" : "API key (optional)",
    placeholder: required ? "Paste API key" : "Leave empty for local providers",
  };
}

type RenderProps = {
  React: typeof ReactNamespace;
  Box: ReactNamespace.ElementType;
  Text: ReactNamespace.ElementType;
};

type BoundView<Props extends RenderProps, Result> = (
  props: Omit<Props, keyof RenderProps>,
) => Result;

export function createInkViews(dependencies: RenderProps) {
  function bind<
    Props extends RenderProps,
    Result extends ReactNamespace.ReactElement | null,
  >(
    view: (props: Props) => Result,
  ): BoundView<Props, Result> {
    return (props) => view({ ...dependencies, ...props } as Props);
  }

  return {
    NarrowTerminal: bind(NarrowTerminal),
    Header: bind(Header),
    ProviderSetupPanel: bind(ProviderSetupPanel),
    MessageList: bind(MessageList),
    RuntimeActivityWorkspace: bind(RuntimeActivityWorkspace),
    TranscriptPosition: bind(TranscriptPosition),
    ApprovalPanel: bind(ApprovalPanel),
    CommandPalette: bind(CommandPalette),
    StatusLine: bind(StatusLine),
    PromptLine: bind(PromptLine),
  };
}
