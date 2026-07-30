"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.createCursorSynchronizedStdout = createCursorSynchronizedStdout;
exports.runKagentInk = runKagentInk;
/** Bind React and Ink once, then mount the terminal application. */
const App_1 = require("./App");
const dynamicImport = new Function("specifier", "return import(specifier)");
function createCursorSynchronizedStdout(target) {
    let desiredControl = null;
    let positionedControl = null;
    const cursor = {
        update(control) {
            desiredControl = control;
        },
    };
    const stdout = new Proxy(target, {
        get(stream, property) {
            if (property === "write") {
                return (...args) => {
                    if (positionedControl) {
                        stream.write(positionedControl.restore);
                        positionedControl = null;
                    }
                    const result = Reflect.apply(stream.write, stream, args);
                    if (desiredControl) {
                        stream.write(desiredControl.position);
                        positionedControl = desiredControl;
                    }
                    return result;
                };
            }
            const value = Reflect.get(stream, property, stream);
            return typeof value === "function"
                ? value.bind(stream)
                : value;
        },
        set(stream, property, value) {
            return Reflect.set(stream, property, value, stream);
        },
    });
    return { cursor, stdout };
}
async function runKagentInkWithImport(importModule) {
    try {
        const React = (await importModule("react"));
        const Ink = (await importModule("ink"));
        const synchronized = process.stdout.isTTY
            ? createCursorSynchronizedStdout(process.stdout)
            : {
                cursor: { update: () => undefined },
                stdout: process.stdout,
            };
        const element = React.createElement(App_1.KagentInkApp, {
            React,
            Ink: Ink,
            terminalCursor: synchronized.cursor,
        });
        Ink.render(element, {
            exitOnCtrlC: false,
            stdout: synchronized.stdout,
        });
    }
    catch (error) {
        throw new Error(`kagent: terminal UI unavailable: ${errorMessage(error)}`, {
            cause: error,
        });
    }
}
async function runKagentInk(_args) {
    await runKagentInkWithImport(dynamicImport);
}
function errorMessage(error) {
    return error instanceof Error ? error.message : String(error);
}
module.exports = {
    _internals: { runKagentInkWithImport },
    createCursorSynchronizedStdout,
    runKagentInk,
};
