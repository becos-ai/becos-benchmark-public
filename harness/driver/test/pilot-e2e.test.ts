/** Real OpenCode + local Python spend gateway + fake model; never an external LLM. */
import { expect, test } from "bun:test"
import { mkdtempSync, mkdirSync, readFileSync, readdirSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { startHost } from "../src/run-session.ts"
import { arm1Config, httpGate, runPilot } from "../src/run-pilot.ts"

const bin = process.env.OPENCODE_V2_BIN
const fixture = process.env.PILOT_FAKE_GATE_SERVER

test.skipIf(!bin || !fixture)("real OpenCode keeps all ten task turns in one session through the request gate", async () => {
  const root = mkdtempSync(join(tmpdir(), "pilot-real-opencode-"))
  const repo = join(root, "repo")
  mkdirSync(repo)
  const server = Bun.spawn(["/usr/bin/python3", fixture!, root], {
    env: { PATH: process.env.PATH! }, stdout: "pipe", stderr: "pipe",
  })
  const reader = server.stdout.getReader()
  let text = ""
  const deadline = Date.now() + 10_000
  try {
    while (!text.includes("\n")) {
      if (Date.now() >= deadline) throw new Error("fake gateway startup timeout")
      const next = await Promise.race([reader.read(), new Promise<never>((_, reject) => setTimeout(() => reject(new Error("fake gateway did not start")), 10_000))])
      if (next.done) throw new Error("fake gateway exited: " + await new Response(server.stderr).text())
      text += new TextDecoder().decode(next.value)
    }
    const endpoint = JSON.parse(text.split("\n")[0])
    const hostSpec: any = {
      runID: "pilot-free-e2e", opencodeBin: bin, directory: repo, stateDir: join(root, "state"), outDir: join(root, "host-out"),
      opencodeConfig: arm1Config(endpoint.inference), model: { providerID: "openrouter", id: "z-ai/glm-4.6", variant: "thinking" },
      prompt: "unused: the pilot controller supplies one task at a time", forwardEnv: [],
      env: { OPENROUTER_API_KEY: "fixture-inference", OPENCODE_DISABLE_MODELS_FETCH: "1" },
      watchdog: { startupMs: 30_000, hardMs: 60_000, idleMs: 30_000, pollMs: 100 },
      pricing: { inputPerM: 0.55, cachedPerM: 0.11, outputPerM: 2.2 }, budget: null,
    }
    const result = await runPilot({ runID: "pilot-free-e2e", arm: "arm-1", directory: repo, outDir: join(root, "out"),
      model: hostSpec.model, tasks: Array.from({ length: 10 }, (_, i) => ({ id: `R${String(i + 1).padStart(2, "0")}`,
        prompt: `FAKE_TASK_${String(i + 1).padStart(2, "0")}: Reply with done. Do not use any tools.` })),
      taskMs: 30_000, startupMs: 30_000, idleMs: 20_000, pollMs: 20, pricing: hostSpec.pricing,
      redact: ["fixture-inference", "fixture-control"],
    }, () => startHost(hostSpec), httpGate(endpoint.control, "fixture-control"), async () => {})
    expect(result.outcome).toBe("completed")
    expect(result.tasks).toHaveLength(10)
    expect(new Set(result.tasks.map((row) => row.sessionID)).size).toBe(1)
    expect(result.tasks.every((row) => row.metering.context.calls === 1)).toBe(true)
    const calls = readFileSync(join(root, "fake-upstream.jsonl"), "utf8").trim().split("\n").map((line) => JSON.parse(line))
    expect(calls).toHaveLength(10)
    expect(calls[0].markers).toEqual(["FAKE_TASK_01"])
    expect(calls[9].markers).toHaveLength(10)
    expect(result.tasks[9].metering.context.peak).toBeGreaterThan(result.tasks[0].metering.context.peak)
    console.log(JSON.stringify({ free_e2e_root: root, sessionID: result.sessionID, turns: result.tasks.length }))
  } finally {
    reader.releaseLock()
    server.kill("SIGTERM")
    await server.exited
  }
}, 180_000)

// arm-1s / arm-2s (2026-11-23): a new session per task, NO handoff turn, and only the task's own prompt.
test.skipIf(!bin || !fixture)("session per task without a handoff opens one fresh session per task and sends only that task", async () => {
  const root = mkdtempSync(join(tmpdir(), "pilot-real-opencode-nohandoff-"))
  const repo = join(root, "repo")
  mkdirSync(repo)
  const server = Bun.spawn(["/usr/bin/python3", fixture!, root], {
    env: { PATH: process.env.PATH! }, stdout: "pipe", stderr: "pipe",
  })
  const reader = server.stdout.getReader()
  let text = ""
  const deadline = Date.now() + 10_000
  try {
    while (!text.includes("\n")) {
      if (Date.now() >= deadline) throw new Error("fake gateway startup timeout")
      const next = await Promise.race([reader.read(), new Promise<never>((_, reject) => setTimeout(() => reject(new Error("fake gateway did not start")), 10_000))])
      if (next.done) throw new Error("fake gateway exited: " + await new Response(server.stderr).text())
      text += new TextDecoder().decode(next.value)
    }
    const endpoint = JSON.parse(text.split("\n")[0])
    const hostSpec: any = {
      runID: "pilot-free-e2e-s", opencodeBin: bin, directory: repo, stateDir: join(root, "state"), outDir: join(root, "host-out"),
      opencodeConfig: arm1Config(endpoint.inference), model: { providerID: "openrouter", id: "z-ai/glm-4.6", variant: "thinking" },
      prompt: "unused: the pilot controller supplies one task at a time", forwardEnv: [],
      env: { OPENROUTER_API_KEY: "fixture-inference", OPENCODE_DISABLE_MODELS_FETCH: "1" },
      watchdog: { startupMs: 30_000, hardMs: 60_000, idleMs: 30_000, pollMs: 100 },
      pricing: { inputPerM: 0.55, cachedPerM: 0.11, outputPerM: 2.2 }, budget: null,
    }
    const out = join(root, "out")
    const result = await runPilot({ runID: "pilot-free-e2e-s", arm: "arm-1s", directory: repo, outDir: out,
      model: hostSpec.model, sessionPerTask: true, tasks: Array.from({ length: 10 }, (_, i) => ({ id: `R${String(i + 1).padStart(2, "0")}`,
        prompt: `FAKE_TASK_${String(i + 1).padStart(2, "0")}: Reply with done. Do not use any tools.` })),
      taskMs: 30_000, startupMs: 30_000, idleMs: 20_000, pollMs: 20, pricing: hostSpec.pricing,
      redact: ["fixture-inference", "fixture-control"],
    } as any, () => startHost(hostSpec), httpGate(endpoint.control, "fixture-control"), async () => {})
    expect(result.outcome).toBe("completed")
    expect(result.tasks).toHaveLength(10)
    expect(result.tasks.some((row: any) => String(row.taskID).endsWith("-handoff"))).toBe(false)
    expect(new Set(result.tasks.map((row: any) => row.sessionID)).size).toBe(10)
    const calls = readFileSync(join(root, "fake-upstream.jsonl"), "utf8").trim().split("\n").map((line) => JSON.parse(line))
    expect(calls).toHaveLength(10)
    calls.forEach((call: any, i: number) => expect(call.markers).toEqual([`FAKE_TASK_${String(i + 1).padStart(2, "0")}`]))
    expect(readdirSync(out).some((f) => f.includes("handoff"))).toBe(false)
  } finally {
    reader.releaseLock()
    server.kill("SIGTERM")
    await server.exited
  }
}, 180_000)
