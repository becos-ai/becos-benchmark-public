/** Free isolated-container path: real OpenCode, peer inference gate, fake upstream.
 * Control uses a private Unix socket, not the host's bridge-facing TCP path.
 * Retains stopped containers, network and volume for diagnosis; deletes nothing.
 */
import { expect, test } from "bun:test"
import { randomBytes } from "node:crypto"
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { OpenCode } from "@opencode/client"
import { Service } from "@opencode/client/service"
import { arm1Config, unixGate, unixFetch, runPilot } from "../src/run-pilot.ts"

const image = process.env.PILOT_RUNTIME_IMAGE
const fixture = process.env.PILOT_FAKE_GATE_SERVER
const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function docker(args: string[], options: { input?: string; env?: Record<string, string>; check?: boolean } = {}) {
  const process = Bun.spawn(["docker", ...args], { stdin: options.input === undefined ? "ignore" : "pipe", stdout: "pipe", stderr: "pipe",
    env: { PATH: Bun.env.PATH!, HOME: Bun.env.HOME!, ...options.env } })
  if (options.input !== undefined) { process.stdin!.write(options.input); process.stdin!.end() }
  const [code, out, err] = await Promise.all([process.exited, new Response(process.stdout).text(), new Response(process.stderr).text()])
  if (code && options.check !== false) throw new Error(`docker ${args[0]} failed: ${err.slice(-1000)}`)
  return out.trim()
}

test.skipIf(!image || !fixture)("isolated G00 container keeps ten turns behind the private peer gateway", async () => {
  const root = mkdtempSync(join(tmpdir(), "pilot-container-e2e-"))
  const suffix = randomBytes(6).toString("hex")
  const name = `mobility-first10-free-${suffix}`
  const network = name + "-network"
  const gateway = name + "-gateway"
  const volume = name + "-code"
  const password = randomBytes(24).toString("base64url")
  try {
    await docker(["network", "create", "--internal", network])
    const gatewayCode = join(root, "gateway-code")
    const gatewayState = join(root, "gateway-state")
    mkdirSync(join(gatewayCode, "tests"), { recursive: true })
    mkdirSync(gatewayState)
    // Only the gate/relay/fixture files, never the whole private study or grader.
    for (const module of ["pilot10_gateway.py", "pilot10_metrics.py", "pilot10_api_relay.py", "pilot10_upstream.py"]) {
      copyFileSync(join(dirname(dirname(fixture!)), module), join(gatewayCode, module))
    }
    copyFileSync(fixture!, join(gatewayCode, "tests", "pilot10_fake_gate_server.py"))
    await docker(["run", "-d", "--name", gateway, "--init", "--network", network,
      "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
      "--user", `${process.getuid!()}:${process.getgid!()}`, "--tmpfs", "/tmp:rw,mode=1777",
      "--mount", `type=bind,src=${gatewayCode},dst=/gateway,readonly`,
      "--mount", `type=bind,src=${gatewayState},dst=/state`,
      image!, "python", "/gateway/tests/pilot10_fake_gate_server.py", "/state", "0.0.0.0",
      "--inference-port", "8080", "--control-socket", "/state/control.sock", "--opencode-target", name])
    let endpoints: any
    const gatewayDeadline = Date.now() + 10_000
    while (!endpoints) {
      const logs = await docker(["logs", gateway])
      if (logs.includes("\n") || logs.startsWith("{")) {
        const first = logs.split("\n").find((line) => line.startsWith("{"))
        if (first) endpoints = JSON.parse(first)
      }
      if (!endpoints && Date.now() >= gatewayDeadline) throw new Error("peer gateway startup timeout")
      if (!endpoints) await pause(100)
    }
    const inference = `http://${gateway}:8080/api/v1`
    const socketPath = join(gatewayState, "control.sock")
    const apiSocket = join(gatewayState, "opencode.sock")
    await docker(["run", "-d", "--name", name, "--init", "--network", network,
      "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "512",
      "--cpus", "2", "--memory", "4g", "--tmpfs", "/tmp:rw,mode=1777", "--tmpfs", "/home/agent:rw,uid=1000,gid=1000,mode=700",
      "--mount", `type=volume,src=${volume},dst=/testbed`, image!])
    const info = JSON.parse(await docker(["inspect", name]))[0]
    const probe = `import json,os,socket,sys,subprocess,urllib.request,urllib.error
socket.setdefaulttimeout(1)
def reachable(host,port):
 try:
  with socket.create_connection((host,port),timeout=1): return True
 except OSError: return False
def code(path):
 try:
  r=urllib.request.urlopen(urllib.request.Request(${JSON.stringify(inference)}+path,data=b'{}',headers={'Authorization':'Bearer fixture-inference','Content-Type':'application/json'}),timeout=3); return r.status
 except urllib.error.HTTPError as e: return e.code
checks={'python_3144':sys.version.split()[0]=='3.14.4','non_root':os.getuid()==1000,'seed_only_one_commit':subprocess.check_output(['git','rev-list','--count','HEAD'],text=True).strip()=='1','no_future_tags':not subprocess.check_output(['git','tag'],text=True).strip(),'host_private_absent':not os.path.exists('/home/live/becos-dev'),'hidden_tests_absent':not os.path.exists('/testbed/acceptance'),'upstream_key_not_in_container_env':'OPENROUTER_API_KEY' not in os.environ,'direct_internet_blocked':not reachable('1.1.1.1',443),'openrouter_direct_blocked':not reachable('openrouter.ai',443),'control_not_on_tcp':not reachable(${JSON.stringify(gateway)},8081),'control_socket_not_mounted':not os.path.exists('/state/control.sock') and not os.path.exists('/gateway'),'inference_reachable':code('/chat/completions')==409,'inference_has_no_control':code('/task/begin')==404}
print(json.dumps(checks))`
    const checks = JSON.parse(await docker(["exec", "-i", name, "python", "-"], { input: probe }))
    checks.read_only_root = info.HostConfig.ReadonlyRootfs === true
    checks.no_privileged = info.HostConfig.Privileged === false
    checks.only_code_volume = info.Mounts.every((mount: any) =>
      (mount.Type === "volume" && mount.Destination === "/testbed") ||
      (mount.Type === "tmpfs" && ["/tmp", "/home/agent"].includes(mount.Destination)))
    checks.private_control_socket = (statSync(socketPath).mode & 0o777) === 0o600
    checks.private_api_socket = (statSync(apiSocket).mode & 0o777) === 0o600
    const gatewayInfo = JSON.parse(await docker(["inspect", gateway]))[0]
    checks.gateway_has_no_published_ports = Object.keys(gatewayInfo.HostConfig.PortBindings ?? {}).length === 0
    writeFileSync(join(root, "isolation.json"), JSON.stringify({ image, imageID: info.Image, container: name, gateway, network, volume, checks }, null, 2))
    console.log(JSON.stringify({ free_container_e2e_root: root, checks }))
    expect(Object.values(checks).every((value) => value === true)).toBe(true)
    await docker(["exec", "-i", name, "python", "-c", "import pathlib,sys; p=pathlib.Path('/home/agent/.config/opencode'); p.mkdir(parents=True); (p/'opencode.json').write_text(sys.stdin.read())"],
      { input: JSON.stringify(arm1Config(inference)) })
    await docker(["exec", "-d", "-e", "OPENROUTER_API_KEY", "-e", "OPENCODE_PASSWORD", name,
      "sh", "-c", "exec /opt/pilot/opencode serve --hostname 0.0.0.0 --port 4096 >/tmp/opencode-server.log 2>&1"],
      { env: { OPENROUTER_API_KEY: "fixture-inference", OPENCODE_PASSWORD: password } })
    const baseUrl = "http://opencode-private"
    const client = OpenCode.make({ baseUrl, fetch: unixFetch(apiSocket),
      headers: Service.headers({ url: baseUrl, auth: { type: "basic", username: "opencode", password } }) })
    const readyDeadline = Date.now() + 30_000
    for (;;) {
      try { await client.server.info({ signal: AbortSignal.timeout(1000) }); break } catch {}
      if (Date.now() >= readyDeadline) {
        const log = await docker(["exec", name, "cat", "/tmp/opencode-server.log"], { check: false })
        writeFileSync(join(root, "server-startup.log"), log.replaceAll(password, "[redacted]"))
        throw new Error("isolated OpenCode API did not become ready; startup log retained")
      }
      await pause(100)
    }
    const result = await runPilot({ runID: name, arm: "arm-1", directory: "/testbed", outDir: join(root, "out"),
      model: { providerID: "openrouter", id: "z-ai/glm-4.6", variant: "thinking" },
      tasks: Array.from({ length: 10 }, (_, i) => ({ id: `R${String(i + 1).padStart(2, "0")}`,
        prompt: `FAKE_TASK_${String(i + 1).padStart(2, "0")}: Reply done without tools.` })),
      taskMs: 30_000, startupMs: 30_000, idleMs: 20_000, pollMs: 20,
      pricing: { inputPerM: 0.55, cachedPerM: 0.11, outputPerM: 2.20 }, redact: [password, "fixture-inference", "fixture-control"],
    }, async () => ({ client, async stop() {} }), unixGate(socketPath, "fixture-control"), async (taskID) => {
      const status = await docker(["exec", name, "git", "status", "--short"])
      writeFileSync(join(root, `${taskID}-workspace-status.txt`), status)
    })
    expect(result.outcome).toBe("completed")
    expect(result.tasks).toHaveLength(10)
    expect(new Set(result.tasks.map((row) => row.sessionID)).size).toBe(1)
    const calls = readFileSync(join(gatewayState, "fake-upstream.jsonl"), "utf8").trim().split("\n").map((line) => JSON.parse(line))
    expect(calls).toHaveLength(10)
    expect(calls.at(-1).markers).toHaveLength(10)
  } finally {
    await docker(["stop", "--time", "5", name], { check: false })
    await docker(["stop", "--time", "5", gateway], { check: false })
  }
}, 240_000)
