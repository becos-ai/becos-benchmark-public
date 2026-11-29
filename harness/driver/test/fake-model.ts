/** Loopback OpenAI-compatible chat-completions model for driver tests. Behaviour is chosen by a
 * SCENARIO_* marker in the first user message; no network, no real model. */
export type FakeModel = { url: string; requests: number; paths: string[]; bodies: any[]; stop: () => void }

export function startFakeModel(options: { hostname?: string; port?: number } = {}): FakeModel {
  const state = { requests: 0, paths: [] as string[], bodies: [] as any[] }
  const server = Bun.serve({
    hostname: options.hostname ?? "127.0.0.1", port: options.port ?? 0, idleTimeout: 0,
    async fetch(request) {
      const path = new URL(request.url).pathname
      state.paths.push(`${request.method} ${path}`)
      if (!path.endsWith("/chat/completions")) return new Response("not found", { status: 404 })
      const body = await request.json() as any
      state.requests++
      state.bodies.push(body)
      const messages: any[] = body.messages ?? []
      const all = JSON.stringify(messages)
      const toolResults = messages.filter((m) => m.role === "tool").length
      const lastUser = [...messages].reverse().find((m) => m.role === "user")
      const lastUserText = JSON.stringify(lastUser?.content ?? "")
      let reply: { tool?: { name: string; args: unknown }; text?: string } = { text: "done" }
      if (lastUserText.includes("WRAPUP_MARKER")) reply = { text: "HANDOFF: state X, next step Y" }
      else if (all.includes("SCENARIO_HANG")) { await new Promise(() => {}) }
      else if (all.includes("SCENARIO_FINISH")) reply = toolResults === 0 ? { tool: { name: "shell", args: { command: "echo hi > out.txt", description: "write file" } } } : { text: "fixed" }
      else if (all.includes("SCENARIO_LOOP")) reply = { tool: { name: "shell", args: { command: "true", description: "noop" } } }
      else if (all.includes("SCENARIO_ASK")) reply = toolResults === 0 ? { tool: { name: "shell", args: { command: "echo needs-approval", description: "gated" } } } : { text: "continued" }
      const id = `call_${state.requests}`
      const delta = reply.tool
        ? { role: "assistant", tool_calls: [{ index: 0, id, type: "function", function: { name: reply.tool.name, arguments: JSON.stringify(reply.tool.args) } }] }
        : { role: "assistant", content: reply.text }
      const usage = { prompt_tokens: 1000 + 100 * toolResults, completion_tokens: 20, total_tokens: 1020 + 100 * toolResults,
        prompt_tokens_details: { cached_tokens: toolResults > 0 ? 800 : 0 }, completion_tokens_details: { reasoning_tokens: 5 } }
      const chunks = [
        { choices: [{ index: 0, delta, finish_reason: null }] },
        { choices: [{ index: 0, delta: {}, finish_reason: reply.tool ? "tool_calls" : "stop" }] },
        { choices: [], usage },
      ]
      const sse = chunks.map((c) => `data: ${JSON.stringify({ id: "fake", object: "chat.completion.chunk", created: 1, model: "fake", ...c })}\n\n`).join("") + "data: [DONE]\n\n"
      return new Response(sse, { headers: { "content-type": "text/event-stream" } })
    },
  })
  return { url: `http://127.0.0.1:${server.port}/v1`, get requests() { return state.requests }, paths: state.paths, bodies: state.bodies, stop: () => server.stop(true) }
}
