/** Bind React and Ink once, then mount the terminal application. */
import {
  KagentInkApp,
  type TerminalCursorController,
} from "./App";
import type { PromptTerminalCursorControl } from "./terminal-layout";

type DynamicImport = (specifier: string) => Promise<unknown>;

const dynamicImport = new Function("specifier", "return import(specifier)") as DynamicImport;

export function createCursorSynchronizedStdout(
  target: NodeJS.WriteStream,
): {
  cursor: TerminalCursorController;
  stdout: NodeJS.WriteStream;
} {
  let desiredControl: PromptTerminalCursorControl | null = null;
  let positionedControl: PromptTerminalCursorControl | null = null;
  const cursor: TerminalCursorController = {
    update(control) {
      desiredControl = control;
    },
  };
  const stdout = new Proxy(target, {
    get(stream, property) {
      if (property === "write") {
        return (...args: unknown[]): boolean => {
          if (positionedControl) {
            stream.write(positionedControl.restore);
            positionedControl = null;
          }
          const result = Reflect.apply(stream.write, stream, args) as boolean;
          if (desiredControl) {
            stream.write(desiredControl.position);
            positionedControl = desiredControl;
          }
          return result;
        };
      }
      const value = Reflect.get(stream, property, stream) as unknown;
      return typeof value === "function"
        ? (value as (...args: unknown[]) => unknown).bind(stream)
        : value;
    },
    set(stream, property, value) {
      return Reflect.set(stream, property, value, stream);
    },
  }) as NodeJS.WriteStream;
  return { cursor, stdout };
}

async function runKagentInkWithImport(importModule: DynamicImport): Promise<void> {
  try {
    const React = (await importModule("react")) as typeof import("react");
    const Ink = (await importModule("ink")) as {
      render: (
        element: React.ReactElement,
        options?: { exitOnCtrlC?: boolean; stdout?: NodeJS.WriteStream },
      ) => void;
    };
    const synchronized = process.stdout.isTTY
      ? createCursorSynchronizedStdout(process.stdout)
      : {
          cursor: { update: () => undefined },
          stdout: process.stdout,
        };
    const element = React.createElement(KagentInkApp, {
      React,
      Ink: Ink as never,
      terminalCursor: synchronized.cursor,
    });
    Ink.render(element, {
      exitOnCtrlC: false,
      stdout: synchronized.stdout,
    });
  } catch (error) {
    throw new Error(`kagent: terminal UI unavailable: ${errorMessage(error)}`, {
      cause: error,
    });
  }
}

export async function runKagentInk(_args: string[]): Promise<void> {
  await runKagentInkWithImport(dynamicImport);
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

module.exports = {
  _internals: { runKagentInkWithImport },
  createCursorSynchronizedStdout,
  runKagentInk,
};
