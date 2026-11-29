/** End-to-end driver tests against a REAL OpenCode V2 binary and a loopback fake model.
 * Requires OPENCODE_V2_BIN (e.g. ~/.opencode/bin/opencode); skipped otherwise. No container needed. */
import { afterAll, beforeAll, describe, expect, test } from "bun:test"
import { spawnSync } from "node:child_process"
import { mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { startFakeModel, type FakeModel } from "./fake-model.ts"

const bin = process.env.OPENCODE_V2_BIN
const driver = resolve(import.meta.dir, "../src/run-session.ts")
let model: FakeModel
const roots: string[] = []

beforeAll(() => { model = startFakeModel() })
afterAll(() => { model?.stop(); for (const r of roots) rmSync(r, { recursive: true, force: true }) })

async function run(scenario: string, overrides: Record<string, unknown> = {}, permissions: unknown[] = []) {
  const root = mkdtempSync(join(tmpdir(), "bench-driver-"))
  roots.push(root)
  const repo = join(root, "repo")
  spawnSync("mkdir", ["-p", repo])
  spawnSync("git", ["init", "-q", repo])
  const spec = {
    runID: `test-${scenario}`, opencodeBin: bin, directory: repo, stateDir: join(root, "state"), outDir: join(root, "out"),
    opencodeConfig: {
      providers: { fake: { name: "Fake", package: "@opencode/ai/providers/openai-compatible", env: ["FAKE_API_KEY"],
        settings: { baseURL: model.url }, models: { m: { name: "m" } } } },
      model: "fake/m",
      permissions: [{ action: "*", resource: "*", effect: "allow" }, ...permissions],
    },
    model: { providerID: "fake", id: "m" },
    prompt: `${scenario}: fix the bug`,
    env: { FAKE_API_KEY: "test-key", OPENCODE_DISABLE_MODELS_FETCH: "1" },
    watchdog: { idleMs: 20_000, hardMs: 60_000, pollMs: 300, startupMs: 30_000 },
    budget: null,
    pricing: { inputPerM: 1.75, cachedPerM: 0.175, outputPerM: 14 },
    ...overrides,
  } as any
  if (spec.opencodeConfigExtra) { Object.assign(spec.opencodeConfig, spec.opencodeConfigExtra); delete spec.opencodeConfigExtra }
  writeFileSync(join(root, "spec.json"), JSON.stringify(spec))
  // Async spawn: the fake model lives in THIS process, so the event loop must keep running.
  const child = Bun.spawn(["bun", driver, join(root, "spec.json")], { stdout: "pipe", stderr: "pipe" })
  const code = await child.exited
  const result = { status: code, stderr: await new Response(child.stderr).text() }
  const summaryPath = join(root, "out", "summary.json")
  if (!existsSync(summaryPath)) throw new Error(`no summary; driver stderr: ${result.stderr}`)
  return { code: result.status, summary: JSON.parse(readFileSync(summaryPath, "utf8")), repo, out: join(root, "out") }
}

describe.skipIf(!bin)("driver against real OpenCode V2", () => {
  test("normal finish: tool step + final answer, metrics and file change recorded", async () => {
    const { code, summary, repo } = await run("SCENARIO_FINISH")
    expect(code).toBe(0)
    expect(summary.outcome).toBe("finished")
    expect(summary.metrics.steps).toBeGreaterThanOrEqual(2)
    expect(summary.metrics.tokens.input + summary.metrics.tokens.cacheRead).toBeGreaterThan(0)
    expect(summary.metrics.costUSD).toBeGreaterThan(0)
    expect(readFileSync(join(repo, "out.txt"), "utf8").trim()).toBe("hi")
    expect(summary.humanInputBlocked).toBe(0)
  }, 120_000)

  test("step budget: stops at the step boundary and reports budget_split", async () => {
    const { summary } = await run("SCENARIO_LOOP", { budget: { maxSteps: 3 } })
    expect(summary.outcome).toBe("budget_split")
    expect(summary.budgetHit).toBe("steps")
    expect(summary.metrics.steps).toBeGreaterThanOrEqual(3)
    expect(summary.metrics.steps).toBeLessThanOrEqual(5)
  }, 120_000)

  test("wrap-up after a budget stop saves the handoff note", async () => {
    const { summary, out } = await run("SCENARIO_LOOP", { budget: { maxSteps: 2 }, wrapupPrompt: "WRAPUP_MARKER write a handoff", wrapupMaxSteps: 3 })
    expect(summary.outcome).toBe("budget_split")
    expect(readFileSync(join(out, "handoff.md"), "utf8")).toContain("HANDOFF")
    // One text-only step; it is reported apart from the task's steps.
    expect(summary.handoffTurn.steps).toBe(1)
    expect(summary.handoffTurn.capped).toBe(false)
    expect(summary.handoffTurn.costUSD).toBeGreaterThan(0)
    expect(summary.metrics.steps).toBe(summary.mainTurn.steps + 1)
  }, 120_000)

  test("permission waiting for a human is rejected by the watchdog, run continues", async () => {
    const { summary } = await run("SCENARIO_ASK", {}, [{ action: "shell", resource: "*", effect: "ask" }])
    expect(summary.humanInputBlocked).toBeGreaterThanOrEqual(1)
    expect(["finished", "execution_failed"]).toContain(summary.outcome)
  }, 120_000)

  // Documents why Phase 1 runs WITHOUT the plugin: disabled still registers becos_status (no context).
  test("becos plugin installed but disabled adds only the becos_status tool and no context", async () => {
    const plugin = process.env.BECOS_PLUGIN_DIR
    if (!plugin) return // set BECOS_PLUGIN_DIR to a built becos-oc-v2-plugin checkout to run this check
    const shape = (body: any) => ({
      tools: (body.tools ?? []).map((t: any) => t.function?.name ?? t.name).sort(),
      system: JSON.stringify((body.messages ?? []).filter((m: any) => m.role === "system" || m.role === "developer")),
    })
    model.bodies.length = 0
    await run("SCENARIO_FINISH")
    const bare = shape(model.bodies[0])
    model.bodies.length = 0
    await run("SCENARIO_FINISH", {
      pluginEnv: "VONIC_CODECOLLAB_DISABLED=1\n",
      expectPlugin: "becos.opencode.v2",
      opencodeConfigExtra: { plugins: [{ package: plugin, options: {} }] },
    })
    const disabled = shape(model.bodies[0])
    expect(disabled.tools.filter((t: string) => t !== "becos_status")).toEqual(bare.tools)
    expect(disabled.system.toLowerCase()).not.toContain("becos")
    expect(disabled.system).not.toContain("recalled-memory")
    expect(disabled.system.length).toBe(bare.system.length)
  }, 180_000)

  test("a hung model call ends as stalled_idle", async () => {
    const { summary } = await run("SCENARIO_HANG")
    expect(summary.outcome).toBe("stalled_idle")
  }, 120_000)
})
