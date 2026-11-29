/** Pure fake-client/gate tests: no API key, real model or container required. */
import { expect, test } from "bun:test"
import { mkdtempSync, readFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { arm1Config, runPilot, type GateStatus, type PilotSpec } from "../src/run-pilot.ts"

function fixture(mode = "normal") {
  const root = mkdtempSync(join(tmpdir(), "pilot-unit-"))
  const events: any[] = []
  let wake: (() => void) | undefined, active: string | null = null, denial: string | null = null
  let calls = 0, created = 0, stopped = false
  const prompts: any[] = [], snapshots: string[] = [], workspace: string[] = []
  const emit = (type: string, data: any = {}) => { events.push({ type, data: { sessionID: "persistent-session", ...data } }); wake?.() }
  const status = (): GateStatus => ({ task_id: active, fatal: null, inflight: false, denial,
    spent_usd: String(calls * 0.001), context: { calls, start: calls ? 1000 : null, end: calls ? 2000 : null, peak: calls ? 2000 : null } })
  const gate = {
    async begin(taskID: string) { active = taskID; calls = 0; denial = null; return status() },
    async status() { return status() },
    async end() { const result = status(); active = null; return result },
  }
  const client: any = {
    session: {
      async create() { created++; return { id: "persistent-session" } },
      async prompt(input: any) {
        prompts.push(input)
        workspace.push(active!)
        calls++
        emit("session.tool.called", { name: "shell" })
        if (mode === "compaction") emit("session.compaction.ended")
        emit("session.step.ended", { tokens: { input: 1000, output: 20, reasoning: 2, cache: { read: 0, write: 0 } }, cost: 0.001 })
        if (mode === "cap" && active === "R01") { denial = "cost_limit"; emit("session.execution.failed") }
        else if (mode === "failure") emit("session.execution.failed")
        else emit("session.execution.succeeded")
      },
      async interrupt() { emit("session.execution.interrupted") },
      form: { async list() { return [] } },
    },
    permission: { async list() { return [] } },
    event: { async *subscribe({ signal }: any) {
      yield { type: "server.connected" }
      signal.addEventListener("abort", () => wake?.(), { once: true })
      while (!signal.aborted) {
        if (events.length) yield events.shift()
        else await new Promise<void>((resolve) => { wake = resolve })
      }
    } },
  }
  const spec: PilotSpec = { runID: "free-unit", arm: "arm-1", directory: root, outDir: join(root, "out"),
    model: { providerID: "fake", id: "m" },
    tasks: Array.from({ length: 10 }, (_, i) => ({ id: `R${String(i + 1).padStart(2, "0")}`, prompt: `task-${i + 1}` })),
    taskMs: 5000, startupMs: 1000, idleMs: 1000, pollMs: 1,
    pricing: { inputPerM: 0.55, cachedPerM: 0.11, outputPerM: 2.2 } }
  return { spec, gate, prompts, workspace, snapshots, root,
    host: async () => ({ client, async stop() { stopped = true } }),
    snapshot: async (taskID: string) => { expect(workspace.length).toBe(Number(taskID.slice(1))); snapshots.push(taskID); return { hidden_grade: "must-not-be-prompted" } },
    created: () => created, stopped: () => stopped }
}

test("ten tasks share one session and own code; snapshots never inject grading", async () => {
  const f = fixture()
  const result = await runPilot(f.spec, f.host, f.gate, f.snapshot)
  expect(result.outcome).toBe("completed")
  expect(f.created()).toBe(1)
  expect(f.prompts).toHaveLength(10)
  expect(new Set(f.prompts.map((p) => p.sessionID)).size).toBe(1)
  expect(f.prompts.map((p) => p.text)).toEqual(f.spec.tasks.map((t) => t.prompt))
  expect(f.snapshots).toHaveLength(10)
  expect(f.stopped()).toBe(true)
  expect(result.tasks[0].metering.context.peak).toBe(2000)
  expect(readFileSync(join(f.spec.outDir, "summary.json"), "utf8")).not.toContain("must-not-be-prompted")
})

test("ordinary cost-cap incompletion continues in the same session", async () => {
  const f = fixture("cap")
  const result = await runPilot(f.spec, f.host, f.gate, f.snapshot)
  expect(result.outcome).toBe("completed")
  expect(result.tasks[0].outcome).toBe("incomplete_cost_limit")
  expect(f.created()).toBe(1)
  expect(f.prompts).toHaveLength(10)
})

test("provider failure stops progression and retains failed-task metrics", async () => {
  const f = fixture("failure")
  const result = await runPilot(f.spec, f.host, f.gate, f.snapshot)
  expect(result.outcome).toBe("infrastructure_stopped")
  expect(f.prompts).toHaveLength(1)
  expect(f.snapshots).toHaveLength(0)
  expect(result.tasks[0].outcome).toBe("infrastructure_failed")
  expect(result.tasks[0].metering.spent_usd).toBe("0.001")
})

test("compaction events are attributed without resetting the session", async () => {
  const f = fixture("compaction")
  const result = await runPilot(f.spec, f.host, f.gate, f.snapshot)
  expect(result.tasks.every((row) => row.metrics.compactions === 1)).toBe(true)
  expect(f.created()).toBe(1)
})

test("existing run output refuses automatic resume", async () => {
  const f = fixture()
  await runPilot(f.spec, f.host, f.gate, f.snapshot)
  await expect(runPilot(f.spec, f.host, f.gate, f.snapshot)).rejects.toThrow("output exists")
})

test("arm-1 configuration has no memory and retains native pinned OpenRouter routing", () => {
  const config = arm1Config("http://gateway:8000/api/v1")
  expect(config.plugins).toEqual([])
  expect(config.compaction.auto).toBe(true)
  expect(config.providers.openrouter.models["z-ai/glm-4.6"].settings.provider).toEqual({ order: ["novita"], quantizations: ["bf16"], allow_fallbacks: false })
  expect(config.permissions.some((r) => r.action === "subagent" && r.effect === "deny")).toBe(true)
})
