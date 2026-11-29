/** Pure/fake-client tests: no OpenCode binary, model API or Docker. */
import { describe, expect, test } from "bun:test"
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { main } from "../src/run-session.ts"
import { stoppedOutcome } from "../src/stopping.ts"

test("natural success or failure outranks a racing budget request", () => {
  expect(stoppedOutcome({ kind: "succeeded" }, "steps")).toBe("finished")
  expect(stoppedOutcome({ kind: "failed" }, "steps")).toBe("execution_failed")
  expect(stoppedOutcome({ kind: "interrupted" }, "steps")).toBe("budget_split")
  expect(stoppedOutcome({ kind: "interrupted" })).toBe("execution_failed")
})

describe("driver with a fake client", () => {
  for (const mode of ["split", "finish", "interrupt-failure", "gate", "gate-failure"] as const) {
    test(`10-step boundary: ${mode}`, async () => {
      const root = mkdtempSync(join(tmpdir(), "bench-stop-unit-"))
      const queue: any[] = [{ type: "server.connected" }]
      let interrupts = 0, stopped = false
      const sid = "ses_main"
      const client: any = {
        server: { info: async () => ({}) },
        plugin: { list: async () => ({ data: [{ id: "test.plugin", state: { status: "active" } }] }) },
        permission: { list: async () => [] },
        session: {
          create: async () => ({ id: sid }), form: { list: async () => [] },
          prompt: async () => {
            // Include a billed subagent step: it must not consume the main-session step budget.
            queue.push({ type: "session.step.ended", data: { sessionID: "ses_child", tokens: { input: 3 } } })
            for (let i = 0; i < 10; i++) queue.push({ type: "session.step.ended", data: { sessionID: sid, tokens: { input: 1 } } })
            if (mode === "finish") queue.push({ type: "session.execution.succeeded", data: { sessionID: sid } })
          },
          interrupt: async () => {
            interrupts++
            if (mode === "interrupt-failure") throw new Error("failed")
            // Let a natural-success event already queued at the boundary win.
            queue.push({ type: "session.execution.interrupted", data: { sessionID: sid } })
          },
        },
        event: { subscribe: ({ signal }: any) => ({ async *[Symbol.asyncIterator]() {
          while (!signal.aborted) {
            if (queue.length) yield queue.shift()
            else await Bun.sleep(1)
          }
        } }) },
      }
      const spec: any = { runID: "unit", opencodeBin: "not-used", directory: root, stateDir: join(root, "state"),
        outDir: join(root, "out"), opencodeConfig: {}, model: { providerID: "fake", id: "fake" }, prompt: "fix",
        watchdog: { startupMs: 1000, pollMs: 50, idleMs: 3000, hardMs: 5000 },
        budget: { maxSteps: 10 }, pricing: { inputPerM: 1, cachedPerM: 1, outputPerM: 1 } }
      const gated = mode === "gate" || mode === "gate-failure"
      if (gated) {
        const gate = join(root, "gate.js")
        writeFileSync(gate, `await Bun.sleep(100); await Bun.write(${JSON.stringify(join(root, "gate-done"))}, "ok");
          console.log(JSON.stringify({status: ${JSON.stringify(mode === "gate" ? "completed" : "failed")}, event_ids: ["ses_main:turn"]}));`)
        spec.expectPlugin = "test.plugin"
        spec.captureGate = { python: process.execPath, script: gate, pluginDir: root, timeoutMs: 3000 }
      }
      writeFileSync(join(root, "spec.json"), JSON.stringify(spec))
      try {
        const code = await main(join(root, "spec.json"), async () => ({ client, child: {} as any,
          stop: async () => {
            if (gated) expect(readFileSync(join(root, "gate-done"), "utf8")).toBe("ok")
            stopped = true
          }, log: () => "" }))
        const summary = JSON.parse(readFileSync(join(root, "out", "summary.json"), "utf8"))
        expect(stopped).toBe(true)
        expect(interrupts).toBe(1)
        expect(summary.metrics.steps).toBe(10)
        expect(summary.metrics.tokens.input).toBe(13)
        const failed = mode === "interrupt-failure" || mode === "gate-failure"
        expect(summary.outcome).toBe(mode === "finish" ? "finished" : failed ? "harness_error" : "budget_split")
        expect(code).toBe(failed ? 2 : 0)
      } finally { rmSync(root, { recursive: true, force: true }) }
    })
  }
})

describe("Phase C handoff turn with a fake client", () => {
  for (const mode of ["handoff", "handoff-capped"] as const) {
    test(`${mode}: handoff is written before the capture gate, which waits for 2 turns`, async () => {
      const root = mkdtempSync(join(tmpdir(), "bench-handoff-unit-"))
      const queue: any[] = [{ type: "server.connected" }]
      let interrupts = 0, prompts = 0, lists = 0
      const sid = "ses_main"
      const client: any = {
        server: { info: async () => ({}) },
        plugin: { list: async () => ({ data: [{ id: "test.plugin", state: { status: "active" } }] }) },
        permission: { list: async () => [] },
        message: { list: async () => (++lists === 1 ? { data: [{ id: "u1", type: "user" }] } :
          { data: [{ id: "u1", type: "user" }, { id: "a9", type: "assistant", content: [{ type: "text", text: "HANDOFF: do X next" }] }] }) },
        session: {
          create: async () => ({ id: sid }), form: { list: async () => [] },
          prompt: async () => {
            if (++prompts === 1) {
              for (let i = 0; i < 10; i++) queue.push({ type: "session.step.ended", data: { sessionID: sid, tokens: { input: 1 } } })
            } else if (mode === "handoff") {
              queue.push({ type: "session.step.ended", data: { sessionID: sid, tokens: { input: 7 } } })
              queue.push({ type: "session.execution.succeeded", data: { sessionID: sid } })
            } else {
              // A model that keeps calling tools in the wrap-up turn: stopped by wrapupMaxSteps.
              for (let i = 0; i < 4; i++) queue.push({ type: "session.step.ended", data: { sessionID: sid, tokens: { input: 7 } } })
            }
          },
          interrupt: async () => { interrupts++; queue.push({ type: "session.execution.interrupted", data: { sessionID: sid } }) },
        },
        event: { subscribe: ({ signal }: any) => ({ async *[Symbol.asyncIterator]() {
          while (!signal.aborted) {
            if (queue.length) yield queue.shift()
            else await Bun.sleep(1)
          }
        } }) },
      }
      const gate = join(root, "gate.js")
      const seen = join(root, "gate-seen.json")
      const handoff = join(root, "out", "handoff.md")
      writeFileSync(gate, `import { existsSync } from "node:fs";
        await Bun.write(${JSON.stringify(seen)}, JSON.stringify({ argv: process.argv.slice(2), handoff: existsSync(${JSON.stringify(handoff)}) }));
        console.log(JSON.stringify({ status: "completed", event_ids: ["ses_main:0", "ses_main:1"] }));`)
      const spec: any = { runID: "unit", opencodeBin: "not-used", directory: root, stateDir: join(root, "state"),
        outDir: join(root, "out"), opencodeConfig: {}, model: { providerID: "fake", id: "fake" }, prompt: "fix",
        watchdog: { startupMs: 1000, pollMs: 50, idleMs: 3000, hardMs: 5000 },
        budget: { maxSteps: 10 }, pricing: { inputPerM: 1, cachedPerM: 1, outputPerM: 1 },
        wrapupPrompt: "write a handoff", wrapupMaxSteps: 2, expectPlugin: "test.plugin",
        captureGate: { python: process.execPath, script: gate, pluginDir: root, timeoutMs: 3000 } }
      writeFileSync(join(root, "spec.json"), JSON.stringify(spec))
      try {
        const code = await main(join(root, "spec.json"), async () => ({ client, child: {} as any, stop: async () => {}, log: () => "" }))
        const summary = JSON.parse(readFileSync(join(root, "out", "summary.json"), "utf8"))
        expect(code).toBe(0)
        expect(summary.outcome).toBe("budget_split")
        expect(summary.mainTurn.steps).toBe(10)
        expect(summary.budgetOvershoot).toBe(0)
        expect(readFileSync(handoff, "utf8")).toBe("HANDOFF: do X next")
        expect(summary.handoffChars).toBe("HANDOFF: do X next".length)
        const gateSeen = JSON.parse(readFileSync(seen, "utf8"))
        expect(gateSeen.handoff).toBe(true)               // the handoff turn ran before the gate
        expect(gateSeen.argv.at(-1)).toBe("2")           // the gate waits for both turns
        if (mode === "handoff") {
          expect(interrupts).toBe(1)
          expect(summary.handoffTurn.steps).toBe(1)
          expect(summary.handoffTurn.capped).toBe(false)
          expect(summary.handoffTurn.tokens.input).toBe(7)
        } else {
          expect(interrupts).toBe(2)
          expect(summary.handoffTurn.capped).toBe(true)
          expect(summary.handoffTurn.steps).toBe(4)
        }
      } finally { rmSync(root, { recursive: true, force: true }) }
    })
  }
})
