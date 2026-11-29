/** Host-side arm-1 coordinator: ten task turns, one OpenCode session, no gold feedback.
 * No CLI/live host constructor: launch/isolation approval belongs to the orchestrator.
 * Do not call run-session.ts repeatedly to emulate this persistent-session treatment.
 */
import { appendFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { request as httpRequest } from "node:http"
import type { OpenCodeClient } from "@opencode/client"
import { emptyMetrics, observe } from "./metrics.ts"
import { Watchdog } from "./watchdog.ts"

export type PilotTask = { id: string; prompt: string }
export type GateStatus = {
  task_id: string | null; inflight: boolean; fatal: string | null; denial: string | null
  spent_usd: string | null; context: { calls: number; start: number | null; end: number | null; peak: number | null }
}
export type PilotGate = {
  begin(taskID: string): Promise<GateStatus>
  status(): Promise<GateStatus>
  end(taskID: string): Promise<GateStatus>
}
export type PilotHost = { client: OpenCodeClient; stop(): Promise<void> }
export type PilotSpec = {
  runID: string; arm: "arm-1" | "arm-2" | "arm-2b" | "arm-1h" | "arm-2c" | "arm-1s" | "arm-2s"; directory: string; outDir: string
  /** Handoff arms (arm-1h, arm-2c): a new session per task; after every task but the last, a handoff turn in
   *  the same session whose reply (cut at handoffMaxChars) is appended to the next task's prompt. */
  sessionPerTask?: boolean; handoffPrompt?: string; handoffIntro?: string; handoffMaxChars?: number
  handoffMaxSteps?: number; handoffMs?: number
  model: { providerID: string; id: string; variant?: string }
  tasks: PilotTask[]; taskMs: number; idleMs: number; startupMs: number; pollMs?: number
  pricing: { inputPerM: number; cachedPerM: number; outputPerM: number }
  redact?: string[]
}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/** Native OpenRouter runtime is retained; only its endpoint/key points at the gate. */
export type PilotModel = { id: string; context: number; output: number; pin: Record<string, unknown>; reasoning?: Record<string, unknown> | null }
/** Original protocol: GLM-4.6 on Novita bf16 (thinking via the OpenCode "thinking" variant). */
export const GLM46: PilotModel = { id: "z-ai/glm-4.6", context: 204800, output: 131072,
  pin: { order: ["novita"], quantizations: ["bf16"], allow_fallbacks: false } }

export function arm1Config(gatewayURL: string, _unused?: unknown, model: PilotModel = GLM46) {
  const endpoint = new URL(gatewayURL)
  if (!["http:", "https:"].includes(endpoint.protocol) || endpoint.username || endpoint.password) throw new Error("invalid inference endpoint")
  return {
    $schema: "https://opencode.ai/config.json",
    model: "openrouter/" + model.id, plugins: [], compaction: { auto: true }, warming: false,
    permissions: [
      { action: "*", resource: "*", effect: "allow" },
      ...["subagent", "question", "websearch", "webfetch"].map((action) => ({ action, resource: "*", effect: "deny" })),
    ],
    policies: [{ action: "tool.use", resource: "subagent:*", effect: "deny" }],
    providers: { openrouter: {
      settings: { baseURL: gatewayURL, encoding: "none" },
      models: { [model.id]: {
        limit: { context: model.context, output: model.output },
        settings: { provider: model.pin, usage: { include: true }, ...(model.reasoning ? { reasoning: model.reasoning } : {}) },
      } },
    } },
  }
}

/** Arm 2: identical to arm 1 plus the pinned becos plugin (capture + automatic recall). */
export function arm2Config(gatewayURL: string, pluginPath = "/opt/becos/plugin", model: PilotModel = GLM46) {
  return { ...arm1Config(gatewayURL, undefined, model), plugins: [{ package: pluginPath, options: {} }] }
}

export function httpGate(url: string, credential: string): PilotGate {
  async function request(path: string, body = {}): Promise<GateStatus> {
    const response = await fetch(url + path, { method: "POST", signal: AbortSignal.timeout(10_000),
      headers: { authorization: "Bearer " + credential, "content-type": "application/json" }, body: JSON.stringify(body) })
    if (!response.ok) throw new Error("host-owned task gate refused control request")
    return await response.json() as GateStatus
  }
  return { begin: (taskID) => request("/task/begin", { task_id: taskID }), status: () => request("/status"),
    end: (taskID) => request("/task/end", { task_id: taskID }) }
}

/** Host-only control path for a gateway container on the private Docker bridge. */
export function unixGate(socketPath: string, credential: string): PilotGate {
  async function request(path: string, body = {}): Promise<GateStatus> {
    const encoded = JSON.stringify(body)
    return await new Promise<GateStatus>((resolve, reject) => {
      const request = httpRequest({ socketPath, path, method: "POST", timeout: 10_000,
        headers: { authorization: "Bearer " + credential, "content-type": "application/json", "content-length": Buffer.byteLength(encoded) } }, (response) => {
        let data = ""
        response.setEncoding("utf8")
        response.on("data", (chunk) => { data += chunk })
        response.on("error", reject)
        response.on("end", () => {
          if (response.statusCode !== 200) return reject(new Error("private control socket refused request"))
          try { resolve(JSON.parse(data) as GateStatus) } catch { reject(new Error("invalid private control response")) }
        })
      })
      request.on("error", reject)
      request.on("timeout", () => { request.destroy(new Error("private control socket timed out")) })
      request.end(encoded)
    })
  }
  return { begin: (taskID) => request("/task/begin", { task_id: taskID }), status: () => request("/status"),
    end: (taskID) => request("/task/end", { task_id: taskID }) }
}

/** Standard fetch interface over a host-private Unix API relay, including SSE. */
export function unixFetch(socketPath: string): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    const source = new Request(input, init)
    const url = new URL(source.url)
    const body = source.body ? Buffer.from(await source.arrayBuffer()) : undefined
    if (source.signal.aborted) throw source.signal.reason
    return await new Promise<Response>((resolve, reject) => {
      const headers = Object.fromEntries(source.headers)
      if (body) headers["content-length"] = String(body.length)
      const request = httpRequest({ socketPath, path: url.pathname + url.search, method: source.method, headers }, (response) => {
        const responseHeaders = new Headers()
        for (const [key, value] of Object.entries(response.headers)) {
          if (value !== undefined) responseHeaders.set(key, Array.isArray(value) ? value.join(", ") : value)
        }
        let closed = false
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            response.on("data", (chunk: Buffer) => { if (!closed) controller.enqueue(new Uint8Array(chunk)) })
            response.on("end", () => { if (!closed) { closed = true; controller.close() } })
            response.on("error", (error) => { if (!closed) { closed = true; controller.error(error) } })
          },
          cancel() { closed = true; response.destroy(); request.destroy() },
        })
        const status = response.statusCode ?? 502
        if ([204, 205, 304].includes(status) || source.method === "HEAD") {
          response.resume()
          resolve(new Response(null, { status, headers: responseHeaders }))
        } else resolve(new Response(stream, { status, headers: responseHeaders }))
      })
      request.on("error", reject)
      source.signal.addEventListener("abort", () => request.destroy(new Error("private API request aborted")), { once: true })
      request.end(body)
    })
  }) as typeof fetch
}

export async function runPilot(spec: PilotSpec, hostFactory: () => Promise<PilotHost>, gate: PilotGate,
                               snapshot: (taskID: string) => Promise<unknown>,
                               beforeTask?: (taskID: string) => Promise<void>) {
  // first10: R01..R10; first10-small: S01..Snn (ordered steps of the same ten requirements).
  const prefix = spec.tasks[0]?.id?.[0]
  const ordered = (prefix === "R" && spec.tasks.length === 10) || (prefix === "S" && spec.tasks.length >= 10 && spec.tasks.length <= 40)
  if (!["arm-1", "arm-2", "arm-2b", "arm-1h", "arm-2c", "arm-1s", "arm-2s"].includes(spec.arm) || !ordered || spec.tasks.some((task, index) => task.id !== `${prefix}${String(index + 1).padStart(2, "0")}` || !task.prompt)) {
    throw new Error("persistent-session arms require the ordered ten-task pilot")
  }
  if (!(spec.taskMs > 0 && spec.taskMs <= 90 * 60_000) || !(spec.idleMs > 0) || !(spec.startupMs > 0)) throw new Error("invalid pilot limits")
  if (existsSync(spec.outDir)) throw new Error("pilot output exists; automatic resume/retry refused")
  mkdirSync(spec.outDir, { recursive: true })
  const redact = (text: string) => (spec.redact ?? []).reduce((value, secret) => secret ? value.replaceAll(secret, "[redacted]") : value, text)
  const save = (name: string, value: unknown) => writeFileSync(join(spec.outDir, name), redact(JSON.stringify(value, null, 2)))
  const eventLog = join(spec.outDir, "events.jsonl")
  const began = Date.now()
  const results: any[] = []
  let host: PilotHost | undefined, pump: Promise<void> | undefined, watchdog: Watchdog | undefined
  let sessionID: string | undefined, connected = false, streamFailed = false, terminal: string | undefined
  let active: PilotTask | undefined, metrics = emptyMetrics(), lastActivity = Date.now(), retries = 0
  const lifetime = new AbortController()
  let failure: string | undefined
  try {
    host = await hostFactory()
    const client = host.client
    const newSession = async (title: string) => {
      const session = await client.session.create({ location: { directory: spec.directory }, model: spec.model, title } as any)
      const id = (session as any).id as string | undefined
      if (!id) throw new Error("session creation returned no identity")
      return id
    }
    const perSession = !!spec.sessionPerTask
    // arm-1h / arm-2c: a new session per task plus a handoff turn. arm-1s / arm-2s (user, 2026-11-23):
    // a new session per task with NO handoff turn and nothing from the previous session in the prompt.
    const withHandoff = perSession && !!spec.handoffPrompt
    sessionID = await newSession(perSession ? `${spec.runID}-${spec.tasks[0]!.id}` : spec.runID)
    pump = (async () => {
      try {
        for await (const event of client.event.subscribe({ signal: lifetime.signal }) as AsyncIterable<any>) {
          if (event.type === "server.connected") connected = true
          const sid = event.data?.sessionID
          if (sid && sid !== sessionID) continue
          appendFileSync(eventLog, redact(JSON.stringify({ taskID: active?.id ?? null, receivedAt: Date.now(), event })) + "\n")
          if (!active) continue
          lastActivity = Date.now()
          observe(metrics, event, spec.pricing)
          if (event.type === "session.retry.scheduled") retries++
          if (event.type === "session.execution.succeeded") terminal = "succeeded"
          if (event.type === "session.execution.failed") terminal = "failed"
          if (event.type === "session.execution.interrupted") terminal = "interrupted"
        }
        if (!lifetime.signal.aborted) streamFailed = true
      } catch { if (!lifetime.signal.aborted) streamFailed = true }
    })()
    const attachDeadline = Date.now() + spec.startupMs
    while (!connected) {
      if (streamFailed || Date.now() >= attachDeadline) throw new Error("live event subscription did not attach")
      await pause(10)
    }
    watchdog = new Watchdog(client, sessionID, spec.directory, 300, () => {})
    watchdog.start()
    // One metered turn in the current session: its own gate window, time cap and (optional) step cap.
    const runTurn = async (windowID: string, text: string, limitMs: number, maxSteps?: number) => {
      active = { id: windowID, prompt: text }
      metrics = emptyMetrics()
      terminal = undefined
      retries = 0
      const start = Date.now()
      lastActivity = start
      const state = await gate.begin(windowID)
      if (state.task_id !== windowID || state.fatal || state.inflight) throw new Error("unsafe task-start gate")
      appendFileSync(eventLog, JSON.stringify({ type: "pilot.task.started", taskID: windowID, sessionID, at: start }) + "\n")
      let requestFailed = false, stopped: string | undefined
      const request = client.session.prompt({ sessionID, text } as any,
        { signal: AbortSignal.timeout(limitMs + 30_000) }).catch(() => { requestFailed = true })
      for (;;) {
        const status = await gate.status()
        if (streamFailed || status.fatal || status.task_id !== windowID) throw new Error("stream or metering integrity failed")
        if (status.denial) stopped = status.denial
        if (!stopped && Date.now() - start >= limitMs) stopped = "time_limit"
        if (!stopped && maxSteps && metrics.steps >= maxSteps && !terminal) stopped = "step_limit"
        if (!stopped && Date.now() - lastActivity >= spec.idleMs) throw new Error("session stalled without activity")
        if (retries && !stopped) throw new Error("model retry scheduled; no automatic paid retry")
        if (requestFailed && !stopped) throw new Error("prompt request failed")
        if (terminal) break
        if (stopped) {
          await client.session.interrupt({ sessionID }, { signal: AbortSignal.timeout(10_000) })
          const settleDeadline = Date.now() + 30_000
          while (!terminal && !streamFailed && Date.now() < settleDeadline) await pause(10)
          if (!terminal) throw new Error("capped task interruption did not settle")
          break
        }
        await pause(spec.pollMs ?? 100)
      }
      await request
      if (terminal !== "succeeded" && !stopped) throw new Error("execution failed without an ordinary task cap")
      const settled = await gate.end(windowID)
      if (settled.fatal || settled.inflight || settled.task_id !== windowID) throw new Error("unsettled task boundary")
      const row: any = { taskID: windowID, sessionID, outcome: stopped ? "incomplete_" + stopped : "turn_finished",
        startedAt: start, endedAt: Date.now(), wallMs: Date.now() - start, metrics, metering: settled }
      active = undefined
      return row
    }
    const messageIDs = async () => {
      const list = (await client.message.list({ sessionID } as any).catch(() => ({ data: [] as any[] }))) as any
      return (list.data ?? list ?? []) as any[]
    }
    let handoff: string | undefined
    for (const [index, task] of spec.tasks.entries()) {
      // Host-only delivery of this task's public package, never future inputs.
      await beforeTask?.(task.id)
      if (perSession && index > 0) {
        // Previous session is finished (its turns were captured); this task starts in a fresh one.
        watchdog?.stop()
        sessionID = await newSession(`${spec.runID}-${task.id}`)
        watchdog = new Watchdog(client, sessionID, spec.directory, 300, () => {})
        watchdog.start()
      }
      const text = perSession && handoff !== undefined ? task.prompt + (spec.handoffIntro ?? "\n\n") + handoff : task.prompt
      const row = await runTurn(task.id, text, spec.taskMs)
      if (perSession) row.promptChars = text.length
      results.push(row)
      save(`${task.id}.json`, row)
      if (withHandoff && index < spec.tasks.length - 1) {
        const seen = new Set((await messageIDs()).map((m: any) => m.id))
        const turn = await runTurn(`${task.id}-handoff`, spec.handoffPrompt!, spec.handoffMs ?? 15 * 60_000, spec.handoffMaxSteps ?? 3)
        await pause(250)
        const fresh = (await messageIDs()).filter((m: any) => !seen.has(m.id) && m.type === "assistant")
        let note = fresh.flatMap((m: any) => (m.content ?? []).filter((c: any) => c.type === "text").map((c: any) => c.text)).join("\n").trim()
        const max = spec.handoffMaxChars ?? 8_000
        turn.handoffChars = note.length
        turn.handoffTruncated = note.length > max
        if (note.length > max) note = note.slice(0, max) + "\n[handoff truncated]"
        writeFileSync(join(spec.outDir, `${task.id}-handoff.md`), redact(note))
        results.push(turn)
        save(`${task.id}-handoff.json`, turn)
        handoff = note
      }
      // The callback only creates a host-side code snapshot (and, for memory arms, waits for capture).
      // Its return value is not sent to the coding session, and no hidden test feedback is prompted.
      await snapshot(task.id)
    }
  } catch (error) {
    failure = error instanceof Error ? error.message : "pilot infrastructure failed"
    if (active) {
      const status = await gate.status().catch(() => null)
      const row = { taskID: active.id, sessionID, outcome: "infrastructure_failed", metrics, metering: status, failure }
      results.push(row)
      save(`${active.id}.json`, row)
    }
  } finally {
    watchdog?.stop()
    if (failure && host && sessionID) await host.client.session.interrupt({ sessionID }, { signal: AbortSignal.timeout(10_000) }).catch(() => {})
    lifetime.abort()
    if (pump) await Promise.race([pump, pause(2000)])
    await host?.stop().catch(() => {})
  }
  const result = { runID: spec.runID, arm: spec.arm, sessionID, outcome: failure ? "infrastructure_stopped" : "completed",
    failure, tasks: results, startedAt: began, endedAt: Date.now(), wallMs: Date.now() - began }
  save("summary.json", result)
  return result
}
