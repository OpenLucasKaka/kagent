"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.shouldRenderPromptPlaceholder = shouldRenderPromptPlaceholder;
exports.shouldRenderInkPromptCursor = shouldRenderInkPromptCursor;
exports.createTerminalLayout = createTerminalLayout;
exports.estimateRuntimeActivityRows = estimateRuntimeActivityRows;
exports.createPromptViewport = createPromptViewport;
exports.createPromptTerminalCursorControl = createPromptTerminalCursorControl;
exports.runtimeActivityPhaseLine = runtimeActivityPhaseLine;
const editor_1 = require("./editor");
const terminal_text_1 = require("./terminal-text");
const terminal_width_1 = require("./terminal-width");
function shouldRenderPromptPlaceholder({ input, disabled, imeSafe, }) {
    return !input && !disabled && !imeSafe;
}
function shouldRenderInkPromptCursor({ input, disabled, imeSafe, }) {
    return Boolean(input) && !disabled && !imeSafe;
}
function createTerminalLayout(columns, rows, overlays) {
    const safeColumns = Math.max(1, columns || 80);
    const safeRows = Math.max(10, rows || 24);
    const tooNarrow = safeColumns < 20;
    const compact = safeColumns < 56;
    const horizontalPadding = compact ? 0 : 1;
    const defaultCommandLimit = compact ? 4 : 6;
    const headerRows = overlays.introVisible === false ? 0 : compact ? 2 : 3;
    const promptChromeRows = 1;
    const fixedBaseRows = headerRows + promptChromeRows;
    const approvalColumns = Math.max(4, safeColumns - horizontalPadding * 2 - (compact ? 0 : 2));
    const approvalRows = estimateApprovalRows(overlays.approval, approvalColumns);
    const commandColumns = Math.max(4, safeColumns - horizontalPadding * 2 - (compact ? 0 : 2));
    const commandExtraRows = estimateCommandExtraRows(overlays.commandMenu, compact, commandColumns);
    const activityColumns = Math.max(4, safeColumns - horizontalPadding * 2);
    const activityRows = overlays.activity
        ? estimateRuntimeActivityRows(overlays.activity, activityColumns, compact)
        : 0;
    const minimumActivityRows = overlays.activity ? 1 : 0;
    const commandCapacity = Math.max(1, safeRows - 1 - fixedBaseRows - 1 - commandExtraRows - approvalRows -
        minimumActivityRows);
    const commandLimit = overlays.commandMenu
        ? Math.min(defaultCommandLimit, commandCapacity)
        : defaultCommandLimit;
    const promptColumns = Math.max(4, safeColumns - horizontalPadding * 2 - 2);
    const visibleCommandRows = overlays.commandMenu && overlays.commandMenu !== true
        ? Math.min(commandLimit, overlays.commandMenu.options.length)
        : commandLimit;
    const commandRows = overlays.commandMenu
        ? visibleCommandRows + commandExtraRows
        : 0;
    const promptRowLimit = Math.max(1, Math.min(compact ? 4 : 6, safeRows - 1 - fixedBaseRows - approvalRows - commandRows -
        minimumActivityRows));
    const promptRows = overlays.prompt === undefined
        ? 1
        : (0, terminal_width_1.estimateTextRows)(createPromptViewport(overlays.prompt, overlays.promptCursor ?? (0, editor_1.splitGraphemes)(overlays.prompt).length, promptColumns, promptRowLimit).rendered, promptColumns);
    const baseRows = fixedBaseRows + promptRows;
    const activityRowLimit = overlays.activity
        ? Math.min(activityRows, Math.max(1, safeRows - 1 - baseRows - approvalRows - commandRows))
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
        reservedRows: Math.min(safeRows - 1, baseRows + approvalRows + commandRows + activityRowLimit),
        ...(overlays.activity ? { activityRowLimit } : {}),
    };
}
function estimateRuntimeActivityRows(activity, columns, compact) {
    const safeColumns = Math.max(4, columns);
    const rows = (value) => Math.max(1, (0, terminal_width_1.estimateTextRows)(value, safeColumns));
    const phaseRows = rows(runtimeActivityPhaseLine(activity.phase, " · 99s", safeColumns));
    const detailRows = activity.detail ? rows(activity.detail) : 0;
    const outcomeRows = !compact && activity.latestOutcome
        ? rows(activity.latestOutcome)
        : 0;
    const footerRows = rows(`${activity.completedCount} completed · Ctrl+O details · Esc stop`);
    const timelineRows = activity.expanded
        ? activity.timeline.slice(-2).reduce((total, item) => total + rows([item.title, item.detail].filter(Boolean).join(" · ")), 0)
        : 0;
    return phaseRows + detailRows + outcomeRows + footerRows + timelineRows;
}
function estimateApprovalRows(approval, columns) {
    if (!approval) {
        return 0;
    }
    if (approval === true) {
        return 8;
    }
    const rows = (value) => value ? (0, terminal_width_1.estimateTextRows)(value, columns) : 0;
    const detailRows = approval.showDetails
        ? (approval.details ?? []).reduce((total, detail) => total + rows(`  ${detail}`), 0)
        : 0;
    const detailMarginRows = approval.showDetails && approval.details?.length ? 1 : 0;
    const reasonRows = approval.showDetails ? rows(approval.reason) : 0;
    return (5 +
        rows(approval.title) +
        rows(approval.target) +
        rows("←→ select · enter confirm · d details") +
        detailMarginRows +
        detailRows +
        reasonRows);
}
function estimateCommandExtraRows(menu, compact, columns) {
    if (!menu) {
        return 0;
    }
    if (menu === true) {
        return compact ? 3 : 2;
    }
    const helpRows = (0, terminal_width_1.estimateTextRows)("↑↓ choose · tab complete · enter run", columns);
    const selected = menu.options[menu.selectedIndex];
    const descriptionRows = compact && selected
        ? (0, terminal_width_1.estimateTextRows)(`  ${selected.description}`, columns)
        : 0;
    return 1 + helpRows + descriptionRows;
}
function createPromptViewport(input, cursor, columns, maxRows) {
    const characters = (0, editor_1.splitGraphemes)(input);
    const safeCursor = Math.min(Math.max(cursor, 0), characters.length);
    const safeColumns = Math.max(4, columns);
    const safeRows = Math.max(1, maxRows);
    const preserveActiveNewline = safeRows > 1;
    let start = safeCursor;
    let end = Math.min(characters.length, safeCursor + 1);
    while (start > 0 &&
        promptViewportRows(characters, safeCursor, start - 1, end, safeColumns, preserveActiveNewline) <= safeRows) {
        start -= 1;
    }
    while (end < characters.length &&
        promptViewportRows(characters, safeCursor, start, end + 1, safeColumns, preserveActiveNewline) <= safeRows) {
        end += 1;
    }
    return promptViewportParts(characters, safeCursor, start, end, preserveActiveNewline);
}
function createPromptTerminalCursorControl({ input, cursor, columns, maxRows, horizontalPadding, }) {
    const viewport = createPromptViewport(input, cursor, columns, maxRows);
    const safeColumns = Math.max(4, columns);
    const cursorPosition = textEndPosition(viewport.before, safeColumns);
    const promptRows = (0, terminal_width_1.estimateTextRows)(viewport.rendered, safeColumns);
    const up = Math.max(1, promptRows - cursorPosition.row);
    const right = Math.max(0, horizontalPadding + 2 + cursorPosition.column);
    return {
        position: `${showTerminalCursor()}\r${moveCursorUp(up)}${moveCursorRight(right)}`,
        restore: `\r${moveCursorDown(up)}`,
    };
}
function promptViewportRows(characters, cursor, start, end, columns, preserveActiveNewline) {
    return (0, terminal_width_1.estimateTextRows)(promptViewportParts(characters, cursor, start, end, preserveActiveNewline).rendered, columns);
}
function promptViewportParts(characters, cursor, start, end, preserveActiveNewline) {
    const prefixClipped = start > 0;
    const suffixClipped = end < characters.length;
    const rawActive = characters[cursor] || " ";
    const active = rawActive === "\n" ? (preserveActiveNewline ? " " : "↵") : rawActive;
    const before = `${prefixClipped ? "…" : ""}${characters
        .slice(start, cursor)
        .join("")}`;
    const after = `${rawActive === "\n" && preserveActiveNewline ? "\n" : ""}${characters.slice(cursor + 1, end).join("")}${suffixClipped ? "…" : ""}`;
    return {
        before,
        active,
        after,
        rendered: `${before}${active}${after}`,
        prefixClipped,
        suffixClipped,
    };
}
function textEndPosition(text, columns) {
    let row = 0;
    let column = 0;
    for (const grapheme of (0, editor_1.splitGraphemes)(text)) {
        if (grapheme === "\n") {
            row += 1;
            column = 0;
            continue;
        }
        const width = Math.max(0, (0, terminal_text_1.terminalGraphemeWidth)(grapheme));
        if (column + width >= columns) {
            row += 1;
            column = 0;
        }
        else {
            column += width;
        }
    }
    return { row, column };
}
function showTerminalCursor() {
    return "\u001b[?25h";
}
function moveCursorUp(rows) {
    return rows > 0 ? `\u001b[${rows}A` : "";
}
function moveCursorDown(rows) {
    return rows > 0 ? `\u001b[${rows}B` : "";
}
function moveCursorRight(columns) {
    return columns > 0 ? `\u001b[${columns}C` : "";
}
function runtimeActivityPhaseLine(phase, elapsed, columns, spinner = "⠋") {
    const value = `${spinner} ${(0, terminal_text_1.terminalSafeText)(phase)}${elapsed}`;
    if ((0, terminal_width_1.estimateTextRows)(value, columns) <= 1) {
        return value;
    }
    const ellipsis = "…";
    const limit = Math.max(1, columns - (0, terminal_text_1.terminalGraphemeWidth)(ellipsis));
    let width = 0;
    const visible = [];
    for (const grapheme of (0, editor_1.splitGraphemes)(value)) {
        const graphemeWidth = (0, terminal_text_1.terminalGraphemeWidth)(grapheme);
        if (width + graphemeWidth > limit) {
            break;
        }
        width += graphemeWidth;
        visible.push(grapheme);
    }
    return `${visible.join("")}${ellipsis}`;
}
