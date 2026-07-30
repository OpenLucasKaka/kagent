/** Pure terminal geometry, row budgeting, prompt viewport, and cursor escape math. */
import type { RuntimeActivityState } from "./activity";
import type { CommandMenuState } from "./commands";
import { splitGraphemes } from "./editor";
import type { ApprovalRequiredEvent } from "./protocol";
import { terminalGraphemeWidth, terminalSafeText } from "./terminal-text";
import { estimateTextRows } from "./terminal-width";

export type TerminalLayout = {
  columns: number;
  rows: number;
  compact: boolean;
  tooNarrow: boolean;
  horizontalPadding: number;
  commandLimit: number;
  promptColumns: number;
  promptRowLimit: number;
  reservedRows: number;
  activityRowLimit?: number;
};

export type PromptViewport = {
  before: string;
  active: string;
  after: string;
  rendered: string;
  prefixClipped: boolean;
  suffixClipped: boolean;
};

export type PromptTerminalCursorControl = {
  position: string;
  restore: string;
};

export function shouldRenderPromptPlaceholder({
  input,
  disabled,
  imeSafe,
}: {
  input: string;
  disabled: boolean;
  imeSafe: boolean;
}): boolean {
  return !input && !disabled && !imeSafe;
}

export function shouldRenderInkPromptCursor({
  input,
  disabled,
  imeSafe,
}: {
  input: string;
  disabled: boolean;
  imeSafe: boolean;
}): boolean {
  return Boolean(input) && !disabled && !imeSafe;
}

type ApprovalLayout = Pick<
  ApprovalRequiredEvent,
  "title" | "target" | "reason" | "details"
> & { showDetails?: boolean };

export function createTerminalLayout(
  columns: number,
  rows: number,
  overlays: {
    approval: boolean | ApprovalLayout;
    commandMenu: boolean | CommandMenuState;
    introVisible?: boolean;
    activity?: RuntimeActivityState | null;
    prompt?: string;
    promptCursor?: number;
  },
): TerminalLayout {
  const safeColumns = Math.max(1, columns || 80);
  const safeRows = Math.max(10, rows || 24);
  const tooNarrow = safeColumns < 20;
  const compact = safeColumns < 56;
  const horizontalPadding = compact ? 0 : 1;
  const defaultCommandLimit = compact ? 4 : 6;
  const headerRows = overlays.introVisible === false ? 0 : compact ? 2 : 3;
  const promptChromeRows = 1;
  const fixedBaseRows = headerRows + promptChromeRows;
  const approvalColumns = Math.max(
    4,
    safeColumns - horizontalPadding * 2 - (compact ? 0 : 2),
  );
  const approvalRows = estimateApprovalRows(overlays.approval, approvalColumns);
  const commandColumns = Math.max(
    4,
    safeColumns - horizontalPadding * 2 - (compact ? 0 : 2),
  );
  const commandExtraRows = estimateCommandExtraRows(
    overlays.commandMenu,
    compact,
    commandColumns,
  );
  const activityColumns = Math.max(4, safeColumns - horizontalPadding * 2);
  const activityRows = overlays.activity
    ? estimateRuntimeActivityRows(overlays.activity, activityColumns, compact)
    : 0;
  const minimumActivityRows = overlays.activity ? 1 : 0;
  const commandCapacity = Math.max(
    1,
    safeRows - 1 - fixedBaseRows - 1 - commandExtraRows - approvalRows -
      minimumActivityRows,
  );
  const commandLimit = overlays.commandMenu
    ? Math.min(defaultCommandLimit, commandCapacity)
    : defaultCommandLimit;
  const promptColumns = Math.max(4, safeColumns - horizontalPadding * 2 - 2);
  const visibleCommandRows =
    overlays.commandMenu && overlays.commandMenu !== true
      ? Math.min(commandLimit, overlays.commandMenu.options.length)
      : commandLimit;
  const commandRows = overlays.commandMenu
    ? visibleCommandRows + commandExtraRows
    : 0;
  const promptRowLimit = Math.max(
    1,
    Math.min(
      compact ? 4 : 6,
      safeRows - 1 - fixedBaseRows - approvalRows - commandRows -
        minimumActivityRows,
    ),
  );
  const promptRows = overlays.prompt === undefined
    ? 1
    : estimateTextRows(
        createPromptViewport(
          overlays.prompt,
          overlays.promptCursor ?? splitGraphemes(overlays.prompt).length,
          promptColumns,
          promptRowLimit,
        ).rendered,
        promptColumns,
      );
  const baseRows = fixedBaseRows + promptRows;
  const activityRowLimit = overlays.activity
    ? Math.min(
        activityRows,
        Math.max(
          1,
          safeRows - 1 - baseRows - approvalRows - commandRows,
        ),
      )
    : 0;
  return {
    columns: safeColumns,
    rows: safeRows,
    compact,
    tooNarrow,
    horizontalPadding,
    commandLimit,
    promptColumns,
    promptRowLimit,
    reservedRows: Math.min(
      safeRows - 1,
      baseRows + approvalRows + commandRows + activityRowLimit,
    ),
    ...(overlays.activity ? { activityRowLimit } : {}),
  };
}

export function estimateRuntimeActivityRows(
  activity: RuntimeActivityState,
  columns: number,
  compact: boolean,
): number {
  const safeColumns = Math.max(4, columns);
  const rows = (value: string): number =>
    Math.max(1, estimateTextRows(value, safeColumns));
  const phaseRows = rows(
    runtimeActivityPhaseLine(activity.phase, " · 99s", safeColumns),
  );
  const detailRows = activity.detail ? rows(activity.detail) : 0;
  const outcomeRows = !compact && activity.latestOutcome
    ? rows(activity.latestOutcome)
    : 0;
  const footerRows = rows(
    `${activity.completedCount} completed · Ctrl+O details · Esc stop`,
  );
  const timelineRows = activity.expanded
    ? activity.timeline.slice(-2).reduce(
        (total, item) =>
          total + rows([item.title, item.detail].filter(Boolean).join(" · ")),
        0,
      )
    : 0;
  return phaseRows + detailRows + outcomeRows + footerRows + timelineRows;
}

function estimateApprovalRows(
  approval: boolean | ApprovalLayout,
  columns: number,
): number {
  if (!approval) {
    return 0;
  }
  if (approval === true) {
    return 8;
  }
  const rows = (value: string): number =>
    value ? estimateTextRows(value, columns) : 0;
  const detailRows = approval.showDetails
    ? (approval.details ?? []).reduce(
        (total, detail) => total + rows(`  ${detail}`),
        0,
      )
    : 0;
  const detailMarginRows = approval.showDetails && approval.details?.length ? 1 : 0;
  const reasonRows = approval.showDetails ? rows(approval.reason) : 0;
  return (
    5 +
    rows(approval.title) +
    rows(approval.target) +
    rows("←→ select · enter confirm · d details") +
    detailMarginRows +
    detailRows +
    reasonRows
  );
}

function estimateCommandExtraRows(
  menu: boolean | CommandMenuState,
  compact: boolean,
  columns: number,
): number {
  if (!menu) {
    return 0;
  }
  if (menu === true) {
    return compact ? 3 : 2;
  }
  const helpRows = estimateTextRows(
    "↑↓ choose · tab complete · enter run",
    columns,
  );
  const selected = menu.options[menu.selectedIndex];
  const descriptionRows = compact && selected
    ? estimateTextRows(`  ${selected.description}`, columns)
    : 0;
  return 1 + helpRows + descriptionRows;
}

export function createPromptViewport(
  input: string,
  cursor: number,
  columns: number,
  maxRows: number,
): PromptViewport {
  const characters = splitGraphemes(input);
  const safeCursor = Math.min(Math.max(cursor, 0), characters.length);
  const safeColumns = Math.max(4, columns);
  const safeRows = Math.max(1, maxRows);
  const preserveActiveNewline = safeRows > 1;
  let start = safeCursor;
  let end = Math.min(characters.length, safeCursor + 1);

  while (
    start > 0 &&
    promptViewportRows(
      characters,
      safeCursor,
      start - 1,
      end,
      safeColumns,
      preserveActiveNewline,
    ) <= safeRows
  ) {
    start -= 1;
  }
  while (
    end < characters.length &&
    promptViewportRows(
      characters,
      safeCursor,
      start,
      end + 1,
      safeColumns,
      preserveActiveNewline,
    ) <= safeRows
  ) {
    end += 1;
  }
  return promptViewportParts(
    characters,
    safeCursor,
    start,
    end,
    preserveActiveNewline,
  );
}

export function createPromptTerminalCursorControl({
  input,
  cursor,
  columns,
  maxRows,
  horizontalPadding,
}: {
  input: string;
  cursor: number;
  columns: number;
  maxRows: number;
  horizontalPadding: number;
}): PromptTerminalCursorControl {
  const viewport = createPromptViewport(input, cursor, columns, maxRows);
  const safeColumns = Math.max(4, columns);
  const cursorPosition = textEndPosition(viewport.before, safeColumns);
  const promptRows = estimateTextRows(viewport.rendered, safeColumns);
  const up = Math.max(1, promptRows - cursorPosition.row);
  const right = Math.max(0, horizontalPadding + 2 + cursorPosition.column);
  return {
    position: `${showTerminalCursor()}\r${moveCursorUp(up)}${moveCursorRight(right)}`,
    restore: `\r${moveCursorDown(up)}`,
  };
}

function promptViewportRows(
  characters: string[],
  cursor: number,
  start: number,
  end: number,
  columns: number,
  preserveActiveNewline: boolean,
): number {
  return estimateTextRows(
    promptViewportParts(
      characters,
      cursor,
      start,
      end,
      preserveActiveNewline,
    ).rendered,
    columns,
  );
}

function promptViewportParts(
  characters: string[],
  cursor: number,
  start: number,
  end: number,
  preserveActiveNewline: boolean,
): PromptViewport {
  const prefixClipped = start > 0;
  const suffixClipped = end < characters.length;
  const rawActive = characters[cursor] || " ";
  const active =
    rawActive === "\n" ? (preserveActiveNewline ? " " : "↵") : rawActive;
  const before = `${prefixClipped ? "…" : ""}${characters
    .slice(start, cursor)
    .join("")}`;
  const after = `${
    rawActive === "\n" && preserveActiveNewline ? "\n" : ""
  }${characters.slice(cursor + 1, end).join("")}${
    suffixClipped ? "…" : ""
  }`;
  return {
    before,
    active,
    after,
    rendered: `${before}${active}${after}`,
    prefixClipped,
    suffixClipped,
  };
}

function textEndPosition(text: string, columns: number): { row: number; column: number } {
  let row = 0;
  let column = 0;
  for (const grapheme of splitGraphemes(text)) {
    if (grapheme === "\n") {
      row += 1;
      column = 0;
      continue;
    }
    const width = Math.max(0, terminalGraphemeWidth(grapheme));
    if (column + width >= columns) {
      row += 1;
      column = 0;
    } else {
      column += width;
    }
  }
  return { row, column };
}

function showTerminalCursor(): string {
  return "\u001b[?25h";
}

function moveCursorUp(rows: number): string {
  return rows > 0 ? `\u001b[${rows}A` : "";
}

function moveCursorDown(rows: number): string {
  return rows > 0 ? `\u001b[${rows}B` : "";
}

function moveCursorRight(columns: number): string {
  return columns > 0 ? `\u001b[${columns}C` : "";
}

export function runtimeActivityPhaseLine(
  phase: string,
  elapsed: string,
  columns: number,
  spinner = "⠋",
): string {
  const value = `${spinner} ${terminalSafeText(phase)}${elapsed}`;
  if (estimateTextRows(value, columns) <= 1) {
    return value;
  }
  const ellipsis = "…";
  const limit = Math.max(1, columns - terminalGraphemeWidth(ellipsis));
  let width = 0;
  const visible: string[] = [];
  for (const grapheme of splitGraphemes(value)) {
    const graphemeWidth = terminalGraphemeWidth(grapheme);
    if (width + graphemeWidth > limit) {
      break;
    }
    width += graphemeWidth;
    visible.push(grapheme);
  }
  return `${visible.join("")}${ellipsis}`;
}
