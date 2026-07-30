import assert from "node:assert/strict";
import test from "node:test";

import { createRuntimeActivityState } from "./activity";
import { createInkViews } from "./ink-views";
import { createTerminalLayout } from "./terminal-layout";
import { estimateTextRows } from "./terminal-width";

test("keeps long CJK and ASCII runtime phases visible within their constrained row budgets", () => {
  for (const [phase, visible] of [
    ["正在整理一份非常长的运行状态说明，确保审批和输入区域始终可见", "正在整理"],
    ["Preparing a detailed runtime status update while approval and prompt remain visible", "Preparing"],
  ]) {
    const activity = { ...createRuntimeActivityState(), phase };
    const layout = createTerminalLayout(40, 10, {
      approval: true,
      commandMenu: false,
      activity,
      prompt: "",
      promptCursor: 0,
    });
    const text: string[] = [];
    const React = {
      createElement(type: unknown, props: unknown, ...children: unknown[]) {
        if (typeof type === "function") {
          return (type as (componentProps: unknown) => unknown)({
            ...(props && typeof props === "object" ? props : {}),
            children,
          });
        }
        text.push(...children.filter((child): child is string => typeof child === "string"));
        return { type, props, children };
      },
    };

    const views = createInkViews({
      React: React as never,
      Box: "Box" as never,
      Text: "Text" as never,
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
    assert.match(rendered, new RegExp(visible));
    assert.ok(estimateTextRows(rendered, layout.columns) <= layout.activityRowLimit!);
  }
});

test("renders runtime activity details and only the newest expanded timeline entries", () => {
  const activity = {
    ...createRuntimeActivityState(),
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
  const text: string[] = [];
  const React = {
    createElement(type: unknown, props: unknown, ...children: unknown[]) {
      if (typeof type === "function") {
        return (type as (componentProps: unknown) => unknown)({
          ...(props && typeof props === "object" ? props : {}),
          children,
        });
      }
      text.push(...children.filter((child): child is string => typeof child === "string"));
      return { type, props, children };
    },
  };

  const views = createInkViews({
    React: React as never,
    Box: "Box" as never,
    Text: "Text" as never,
  });
  views.RuntimeActivityWorkspace({
    activity,
    compact: false,
    frame: 0,
    elapsedSeconds: 4,
    maxRows: 6,
  });

  const rendered = text.join(" ");
  assert.match(rendered, /Writing response · 4s/);
  assert.match(rendered, /Answering in Chinese: 正在整理/);
  assert.match(rendered, /Created summary/);
  assert.match(rendered, /3 completed · Ctrl\+O details · Esc stop/);
  assert.doesNotMatch(rendered, /Old entry/);
  assert.match(rendered, /Recent entry · one/);
  assert.match(rendered, /Newest entry · two/);
});
