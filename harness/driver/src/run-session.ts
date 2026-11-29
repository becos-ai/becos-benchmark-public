/** Run ONE headless OpenCode V2 session for the benchmark and write events.jsonl + summary.json.
 *
 * Usage: bun src/run-session.ts <spec.json>
 *
 * The driver owns the whole session: it starts a private `opencode serve` with isolated HOME/XDG
 * directories, connects with @opencode/client (same pattern as becos-oc-v2-plugin's
 * scripts/native-host.ts), sends the prompt, records every event, enforces the watchdog
 * (nothing may wait for a human) and the optional step/token budget, and stops the server.
 * Exit code: 0 when a summary was written (whatever the outcome), 2 on a harness error.
 */
import { spawn, type ChildProcess } from "node:child_process"
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs"
import { createServer } from "node:net"
import { join } from "node:path"
import { randomBytes } from "node:crypto"
import { OpenCode, type OpenCodeClient } from "@opencode/client"
import { Service } from "@opencode/client/service"
import { readSpec, type Outcome, type SessionSpec } from "./spec.ts"
import { budgetTokens, emptyMetrics, observe, type Metrics } from "./metrics.ts"
import { Watchdog } from "./watchdog.ts"
import { stoppedOutcome, type TurnEnd } from "./stopping.ts"

const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms))

async function freePort(): Promise<number> {
  const socket = createServer()
  await new Promise<void>((done) => socket.listen(0, "127.0.0.1", done))
  const port = (socket.address() as { port: number }).port
  await new Promise<void>((done) => socket.close(() => done()))
  return port
}

export type Host = { client: OpenCodeClient; child: ChildProcess; stop: () => Promise<void>; log: () => string }

/** Start a private V2 server. Secrets reach it only through forwarded env vars. */
export async function startHost(spec: SessionSpec): Promise<Host> {
  const home = join(spec.stateDir, "home")
  const config = join(spec.stateDir, "config")
  mkdirSync(join(config, "opencode"), { recursive: true })
  mkdirSync(home, { recursive: true })
  writeFileSync(join(config, "opencode", "opencode.json"), JSON.stringify(spec.opencodeConfig, null, 2))
  if (typeof spec.pluginEnv === "string") writeFileSync(join(config, "opencode", "oc-codecollab.env"), spec.pluginEnv)
  const port = await freePort()
  const password = randomBytes(24).toString("base64url")
  const forwarded: Record<string, string> = {}
  for (const name of spec.forwardEnv ?? []) if (process.env[name] !== undefined) forwarded[name] = process.env[name]!
  for (const [target, source] of Object.entries(spec.secretEnv ?? {})) {
    if (!process.env[source]) throw new Error(`required environment variable ${source} is not set`)
    forwarded[target] = process.env[source]!
  }
  const env: Record<string, string> = {
    PATH: process.env.PATH || "/usr/local/bin:/usr/bin:/bin",
    HOME: home,
    XDG_CONFIG_HOME: config,
    XDG_DATA_HOME: join(spec.stateDir, "data"),
    XDG_CACHE_HOME: join(spec.stateDir, "cache"),
    XDG_STATE_HOME: join(spec.stateDir, "state"),
    OPENCODE_PASSWORD: password,
    OPENCODE_DISABLE_AUTOUPDATE: "1",
    OPENCODE_DISABLE_CLAUDE_CODE: "1",
    OPENCODE_DISABLE_PROJECT_CONFIG: "1",
    ...forwarded,
    ...(spec.env ?? {}),
  }
  let tail = ""
  const child = spawn(spec.opencodeBin, ["serve", "--hostname", "127.0.0.1", "--port", String(port)], {
    cwd: spec.directory, stdio: ["ignore", "pipe", "pipe"], env,
  })
  const exited = new Promise<void>((done) => { child.once("exit", () => done()); child.once("error", () => done()) })
  const drain = (data: Buffer) => { tail = (tail + data.toString()).slice(-20_000) }
  child.stdout!.on("data", drain)
  child.stderr!.on("data", drain)
  const baseUrl = `http://127.0.0.1:${port}`
  const client = OpenCode.make({ baseUrl, headers: Service.headers({ url: baseUrl, auth: { type: "basic", username: "opencode", password } }) })
  const deadline = Date.now() + spec.watchdog.startupMs
  for (;;) {
    if (child.exitCode !== null) throw new Error(`opencode serve exited at startup (code ${child.exitCode})`)
    try { await client.server.info({ signal: AbortSignal.timeout(1000) }); break } catch { /* not ready */ }
    if (Date.now() > deadline) { child.kill("SIGKILL"); throw new Error("opencode serve readiness timed out") }
    await sleep(150)
  }
  return {
    client, child,
    log: () => tail.replaceAll(password, "[password]"),
    stop: async () => {
      if (child.exitCode !== null) return
      child.kill("SIGTERM")
      const timer = setTimeout(() => child.kill("SIGKILL"), 5000)
      try { await exited } finally { clearTimeout(timer) }
    },
  }
}

export async function main(specPath: string, hostFactory: (spec: SessionSpec) => Promise<Host> = startHost): Promise<number> {
  const spec = readSpec(readFileSync(specPath, "utf8"))
  const secrets = [...Object.values(spec.secretEnv ?? {}).map((name) => process.env[name]),
    ...["OPENROUTER_API_KEY", "VONIC_BECOS_TOKEN"].map((name) => process.env[name])].filter(Boolean) as string[]
  const redact = (text: string) => secrets.reduce((value, secret) => value.replaceAll(secret, "[redacted]"), text)
  mkdirSync(spec.outDir, { recursive: true })
  const eventsPath = join(spec.outDir, "events.jsonl")
  writeFileSync(eventsPath, "")
  const startedAt = Date.now()
  const metrics: Metrics = emptyMetrics()
  const summary: Record<string, unknown> = { runID: spec.runID, model: spec.model, budget: spec.budget, startedAt }
  let host: Host | undefined
  let outcome: Outcome = "harness_error"
  const notes: string[] = []
  const lifetime = new AbortController()
  let watchdog: Watchdog | undefined
  try {
    host = await hostFactory(spec)
    const client = host.client
    summary.server = await client.server.info().catch(() => undefined)
    if (spec.expectPlugin) {
      const deadline = Date.now() + spec.watchdog.startupMs
      let active = false
      while (!active && Date.now() < deadline) {
        const rows = (await client.plugin.list({ location: { directory: spec.directory } }).catch(() => ({ data: [] as any[] }))).data ?? []
        active = rows.some((row: any) => row.id === spec.expectPlugin && row.state?.status === "active")
        if (!active) await sleep(250)
      }
      if (!active) throw new Error(`plugin ${spec.expectPlugin} did not become active`)
    }
    const session = await client.session.create({ location: { directory: spec.directory }, model: spec.model, title: spec.runID } as any)
    const sessionID: string = (session as any).id
    summary.sessionID = sessionID
    summary.sessionStartupMs = Date.now() - startedAt

    // Event pump: record everything for this session; resolve turn ends.
    let turnWaiter: ((end: TurnEnd) => void) | undefined
    let budgetHit: string | undefined
    let lastActivity = Date.now()
    let interrupting = false
    let terminal: TurnEnd | undefined
    let interruptFailed = false
    let streamFailed = false
    let connected = false
    // Wrap-up (handoff) turn: its own step cap, independent of the task budget.
    let wrapping = false
    let wrapStartSteps = 0
    let wrapCapped = false
    const pump = (async () => {
      try {
        for await (const event of client.event.subscribe({ signal: lifetime.signal }) as AsyncIterable<any>) {
          if (event?.type === "server.connected") connected = true
          const sid = event?.data?.sessionID
          const isMain = sid === undefined || sid === sessionID
          // Subagent shell work arrives as "shell.*" (its "session.*" events are filtered below), so
          // count both as activity or an active subagent looks idle to the watchdog.
          if (typeof event?.type === "string" &&
              (event.type.startsWith("session.") || event.type.startsWith("shell."))) lastActivity = Date.now()
          if (!isMain) {
            // Subagent model calls are billed: aggregate their tokens/cost, but keep step/tool counts
            // and the event log main-session-only.
            observe(metrics, event, spec.pricing, false)
            continue
          }
          appendFileSync(eventsPath, redact(JSON.stringify(event)) + "\n")
          observe(metrics, event, spec.pricing)
          if (event?.type === "session.step.ended" && spec.budget && !budgetHit && !interrupting) {
            const tooManySteps = spec.budget.maxSteps !== undefined && metrics.steps >= spec.budget.maxSteps
            const tooManyTokens = spec.budget.maxTokens !== undefined && budgetTokens(metrics.tokens) >= spec.budget.maxTokens
            if (tooManySteps || tooManyTokens) {
              budgetHit = tooManySteps ? "steps" : "tokens"
              interrupting = true
              // Stop at this step boundary. The next model call may already be in flight; it is discarded.
              client.session.interrupt({ sessionID }, { signal: AbortSignal.timeout(10_000) }).catch(() => {
                interruptFailed = true; notes.push("interrupt request failed")
              })
            }
          }
          if (event?.type === "session.step.ended" && wrapping && !wrapCapped && spec.wrapupMaxSteps &&
              metrics.steps - wrapStartSteps >= spec.wrapupMaxSteps) {
            wrapCapped = true
            client.session.interrupt({ sessionID }, { signal: AbortSignal.timeout(10_000) }).catch(() => {
              interruptFailed = true; notes.push("wrap-up interrupt request failed")
            })
          }
          if (event?.type === "session.execution.succeeded") terminal = { kind: "succeeded" }
          else if (event?.type === "session.execution.failed") terminal = { kind: "failed", detail: event.data?.error }
          else if (event?.type === "session.execution.interrupted") terminal = { kind: "interrupted", detail: event.data?.reason }
          else continue
          turnWaiter?.(terminal)
        }
        if (!lifetime.signal.aborted) streamFailed = true
      } catch (error) {
        if (!lifetime.signal.aborted) { streamFailed = true; notes.push("event stream failed") }
      }
    })()

    watchdog = new Watchdog(client, sessionID, spec.directory, spec.watchdog.pollMs, (note) => notes.push(note))
    watchdog.start()

    /** Send one prompt and wait for its turn to end, a stall, or the hard cap. */
    const runTurn = async (text: string, hardDeadline: number): Promise<TurnEnd | "idle" | "hard"> => {
      const ended = new Promise<TurnEnd>((done) => { turnWaiter = done })
      terminal = undefined
      lastActivity = Date.now()
      try {
        await client.session.prompt({ sessionID, text } as any,
          { signal: AbortSignal.timeout(Math.max(1, hardDeadline - Date.now())) })
      } catch (error) {
        if (Date.now() >= hardDeadline) return "hard"
        throw error
      }
      for (;;) {
        const result = await Promise.race([ended, sleep(1000).then(() => undefined)])
        if (result) return result
        if (interruptFailed || streamFailed) throw new Error("interrupt or event stream failed")
        if (Date.now() - lastActivity > spec.watchdog.idleMs) return "idle"
        if (Date.now() > hardDeadline) return "hard"
      }
    }

    const hardDeadline = startedAt + spec.watchdog.hardMs
    // Live-only subscriptions must attach before prompting, otherwise terminal/capture events can be lost.
    const attachDeadline = Date.now() + spec.watchdog.startupMs
    while (!connected) {
      if (streamFailed || Date.now() > attachDeadline) throw new Error("event stream did not attach")
      await sleep(50)
    }
    /** Stop a stalled or overrunning turn and wait for its terminal event, so the plugin can capture it. */
    const settle = async () => {
      await client.session.interrupt({ sessionID }, { signal: AbortSignal.timeout(10_000) }).catch(() => undefined)
      const settleDeadline = Date.now() + 30_000
      while (!terminal && Date.now() < settleDeadline && !streamFailed) await sleep(50)
      if (!terminal) throw new Error("interruption did not settle before teardown")
    }

    const first = await runTurn(spec.prompt, hardDeadline)
    summary.turnEnd = first
    if (first === "idle" || first === "hard") {
      outcome = first === "idle" ? "stalled_idle" : "hard_timeout"
      await settle()
    } else {
      outcome = stoppedOutcome(first, budgetHit)
      if (first.kind === "failed") summary.executionError = first.detail
    }
    if (budgetHit) summary.budgetHit = budgetHit
    summary.terminal = terminal
    // Allow terminal-adjacent usage (including interrupted subagents) to reach the still-live pump.
    await sleep(250)
    const mainTurn = { steps: metrics.steps, tokens: { ...metrics.tokens }, costUSD: metrics.costUSD, wallMs: Date.now() - startedAt }
    summary.mainTurn = mainTurn

    // Phase C: after a budget stop, ask for a handoff in the same session (one more complete turn).
    // It runs BEFORE the capture gate so the gate covers both turns. Its steps do not count toward
    // the task budget; its tokens and cost stay in `metrics` and are also reported as handoffTurn.
    let turnsToCapture = 1
    if (outcome === "budget_split" && spec.wrapupPrompt) {
      const before = (await client.message.list({ sessionID } as any).catch(() => ({ data: [] as any[] }))) as any
      const seen = new Set((before.data ?? before ?? []).map((m: any) => m.id))
      const wrapBegin = Date.now()
      wrapping = true
      wrapStartSteps = metrics.steps
      const wrap = await runTurn(spec.wrapupPrompt, Date.now() + 15 * 60_000)
      if (wrap === "idle" || wrap === "hard") await settle()
      wrapping = false
      turnsToCapture = 2
      await sleep(250)
      const after = (await client.message.list({ sessionID } as any).catch(() => ({ data: [] as any[] }))) as any
      const fresh = (after.data ?? after ?? []).filter((m: any) => !seen.has(m.id) && m.type === "assistant")
      const note = fresh.flatMap((m: any) => (m.content ?? []).filter((c: any) => c.type === "text").map((c: any) => c.text)).join("\n").trim()
      writeFileSync(join(spec.outDir, "handoff.md"), note)
      summary.handoffChars = note.length
      const tokens = Object.fromEntries(Object.entries(metrics.tokens).map(([key, value]) =>
        [key, (value as number) - ((mainTurn.tokens as Record<string, number>)[key] ?? 0)]))
      summary.handoffTurn = { end: wrap, steps: metrics.steps - mainTurn.steps, capped: wrapCapped,
        tokens, costUSD: metrics.costUSD - mainTurn.costUSD, wallMs: Date.now() - wrapBegin }
      summary.wrapupTurnEnd = wrap
    }

    if (spec.captureGate) {
      const gate = spec.captureGate
      const begin = Date.now()
      const env: Record<string, string | undefined> = { ...process.env, HOME: join(spec.stateDir, "home"),
        XDG_CACHE_HOME: join(spec.stateDir, "cache"), XDG_CONFIG_HOME: join(spec.stateDir, "config"),
        XDG_DATA_HOME: join(spec.stateDir, "data"), XDG_STATE_HOME: join(spec.stateDir, "state"),
        VONIC_CODECOLLAB_CLIENT_TAG: "oc", ...(spec.env ?? {}) }
      for (const [target, source] of Object.entries(spec.secretEnv ?? {})) env[target] = process.env[source]
      const child = spawn(gate.python, [gate.script, gate.pluginDir, sessionID, String(gate.timeoutMs), String(turnsToCapture)],
        { cwd: spec.directory, env, stdio: ["ignore", "pipe", "ignore"] })
      let output = ""
      child.stdout!.on("data", (data) => { output = (output + data.toString()).slice(-64_000) })
      const code = await new Promise<number | null>((done) => {
        const timer = setTimeout(() => { child.kill("SIGKILL"); done(null) }, gate.timeoutMs + 5000)
        child.once("exit", (code) => { clearTimeout(timer); done(code) })
        child.once("error", () => { clearTimeout(timer); done(null) })
      })
      summary.ingestWaitMs = Date.now() - begin
      if (code !== 0) throw new Error("capture/ingestion gate failed; task cannot continue")
      const receipt = JSON.parse(output)
      if (receipt.status !== "completed" || !receipt.event_ids?.length) throw new Error("invalid capture gate receipt")
      summary.captureReceipt = receipt
    }

    // A rejected/cancelled request does not end the run (the agent is told to continue without it);
    // the count is reported so such runs can be inspected or excluded.
    await watchdog.poll()
    summary.humanInputBlocked = watchdog.humanInputBlocked
    summary.watchdog = watchdog.report()
    watchdog.stop()
    lifetime.abort()
    await Promise.race([pump, sleep(2000)])
  } catch (error) {
    outcome = "harness_error"
    notes.push(`harness error: ${error instanceof Error ? error.stack ?? error.message : String(error)}`)
  } finally {
    watchdog?.stop()
    lifetime.abort()
    if (host) {
      await host.stop().catch(() => undefined)
    }
  }
  const endedAt = Date.now()
  // Overshoot of the task budget only: the handoff turn's steps are not task steps.
  const taskSteps = (summary.mainTurn as { steps?: number } | undefined)?.steps ?? metrics.steps
  summary.budgetOvershoot = spec.budget?.maxSteps ? Math.max(0, taskSteps - spec.budget.maxSteps) : 0
  Object.assign(summary, { outcome, endedAt, wallMs: endedAt - startedAt, metrics, notes })
  // Redact forwarded credentials even if an upstream error/log echoes them.
  if (host) writeFileSync(join(spec.outDir, "server.log"), redact(host.log()))
  writeFileSync(join(spec.outDir, "summary.json"), redact(JSON.stringify(summary, null, 2)))
  return outcome === "harness_error" ? 2 : 0
}

if (import.meta.main) {
  const path = process.argv[2]
  if (!path) { console.error("usage: run-session.ts <spec.json>"); process.exit(2) }
  main(path).then((code) => process.exit(code), (error) => { console.error(error); process.exit(2) })
}
