/** Host-only attachment adapter. No grading output is ever sent to OpenCode. */
import { readFileSync } from "node:fs"
import { OpenCode } from "@opencode/client"
import { Service } from "@opencode/client/service"
import { runPilot, unixFetch, unixGate, type PilotSpec } from "./run-pilot.ts"

export async function attach(path: string) {
  const config = JSON.parse(readFileSync(path, "utf8"))
  // Generated local credentials arrive by stdin, not argv or saved spec files.
  const credentials = await Bun.stdin.json()
  const baseUrl = "http://opencode-private"
  const client = OpenCode.make({ baseUrl, fetch: unixFetch(config.apiSocket),
    headers: Service.headers({ url: baseUrl, auth: { type: "basic", username: "opencode", password: credentials.password } }) })
  const deadline = Date.now() + config.spec.startupMs
  for (;;) {
    try { await client.server.info({ signal: AbortSignal.timeout(1000) }); break } catch {}
    if (Date.now() >= deadline) throw new Error("private OpenCode API readiness failed")
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  const memory = ["arm-2", "arm-2b", "arm-2c", "arm-2s"].includes(config.spec.arm)
  if (memory) {
    if (!credentials.memoryToken) throw new Error("memory arms require the memory token on stdin")
    // The plugin must be loaded before the first task; a silently absent plugin is arm 1.
    const pluginDeadline = Date.now() + config.spec.startupMs
    let active = false
    while (!active && Date.now() < pluginDeadline) {
      const rows = ((await client.plugin.list({ location: { directory: config.spec.directory } } as any)
        .catch(() => ({ data: [] as any[] }))) as any).data ?? []
      active = rows.some((row: any) => row.id === "becos.opencode.v2" && row.state?.status === "active")
      if (!active) await new Promise((resolve) => setTimeout(resolve, 250))
    }
    if (!active) throw new Error("becos plugin is not active in the arm-2 host")
  }
  async function boundary(action: string, taskID: string) {
    // Only the capture barrier needs the memory token; it never reaches argv, files or logs.
    const env: Record<string, string> = { PATH: process.env.PATH!, HOME: process.env.HOME! }
    if (action === "capture") env.VONIC_BECOS_TOKEN = credentials.memoryToken
    const child = Bun.spawn([...config.boundaryCommand, action, taskID], { stdin: "ignore", stdout: "pipe", stderr: "pipe", env })
    const [code] = await Promise.all([child.exited, new Response(child.stdout).text(), new Response(child.stderr).text()])
    if (code) throw new Error(`host task boundary failed: ${action} ${taskID}`)
  }
  const spec = config.spec as PilotSpec
  spec.redact = [credentials.password, credentials.inference, credentials.control, credentials.memoryToken].filter(Boolean)
  // Arm 2: wait until this task's turn is captured AND ingested (and save recall logs) before the
  // snapshot and before the next task's prompt; the wait is outside the task's time/cost window.
  const afterTask = async (taskID: string) => {
    if (memory) await boundary("capture", taskID)
    await boundary("snapshot", taskID)
  }
  const result = await runPilot(spec, async () => ({ client, async stop() {} }),
    unixGate(config.controlSocket, credentials.control), afterTask, (taskID) => boundary("deliver", taskID))
  return result
}

if (import.meta.main) {
  const result = await attach(process.argv[2]!)
  process.exitCode = result.outcome === "completed" ? 0 : 1
}
