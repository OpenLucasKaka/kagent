"use strict";
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
const strict_1 = __importDefault(require("node:assert/strict"));
const node_test_1 = __importDefault(require("node:test"));
const activity_1 = require("./activity");
const ink_views_1 = require("./ink-views");
const terminal_layout_1 = require("./terminal-layout");
const terminal_width_1 = require("./terminal-width");
(0, node_test_1.default)("keeps long CJK and ASCII runtime phases visible within their constrained row budgets", () => {
    for (const [phase, visible] of [
        ["正在整理一份非常长的运行状态说明，确保审批和输入区域始终可见", "正在整理"],
        ["Preparing a detailed runtime status update while approval and prompt remain visible", "Preparing"],
    ]) {
        const activity = { ...(0, activity_1.createRuntimeActivityState)(), phase };
        const layout = (0, terminal_layout_1.createTerminalLayout)(40, 10, {
            approval: true,
            commandMenu: false,
            activity,
            prompt: "",
            promptCursor: 0,
        });
        const text = [];
        const React = {
            createElement(type, props, ...children) {
                if (typeof type === "function") {
                    return type({
                        ...(props && typeof props === "object" ? props : {}),
                        children,
                    });
                }
                text.push(...children.filter((child) => typeof child === "string"));
                return { type, props, children };
            },
        };
        const views = (0, ink_views_1.createInkViews)({
            React: React,
            Box: "Box",
            Text: "Text",
        });
        views.RuntimeActivityWorkspace({
            activity,
            compact: true,
            frame: 0,
            elapsedSeconds: 4,
            maxRows: layout.activityRowLimit ?? 0,
            columns: layout.columns,
        });
        const rendered = text.join("");
        strict_1.default.match(rendered, new RegExp(visible));
        strict_1.default.ok((0, terminal_width_1.estimateTextRows)(rendered, layout.columns) <= layout.activityRowLimit);
    }
});
(0, node_test_1.default)("renders runtime activity details and only the newest expanded timeline entries", () => {
    const activity = {
        ...(0, activity_1.createRuntimeActivityState)(),
        phase: "Writing response",
        detail: "Answering in Chinese: 正在整理",
        latestOutcome: "Created summary",
        completedCount: 3,
        expanded: true,
        timeline: [
            { title: "Old entry", detail: "hidden" },
            { title: "Recent entry", detail: "one" },
            { title: "Newest entry", detail: "two" },
        ],
    };
    const text = [];
    const React = {
        createElement(type, props, ...children) {
            if (typeof type === "function") {
                return type({
                    ...(props && typeof props === "object" ? props : {}),
                    children,
                });
            }
            text.push(...children.filter((child) => typeof child === "string"));
            return { type, props, children };
        },
    };
    const views = (0, ink_views_1.createInkViews)({
        React: React,
        Box: "Box",
        Text: "Text",
    });
    views.RuntimeActivityWorkspace({
        activity,
        compact: false,
        frame: 0,
        elapsedSeconds: 4,
        maxRows: 6,
    });
    const rendered = text.join(" ");
    strict_1.default.match(rendered, /Writing response · 4s/);
    strict_1.default.match(rendered, /Answering in Chinese: 正在整理/);
    strict_1.default.match(rendered, /Created summary/);
    strict_1.default.match(rendered, /3 completed · Ctrl\+O details · Esc stop/);
    strict_1.default.doesNotMatch(rendered, /Old entry/);
    strict_1.default.match(rendered, /Recent entry · one/);
    strict_1.default.match(rendered, /Newest entry · two/);
});
