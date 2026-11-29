/** Nothing in an automated run may wait for a human. Prevention is in the OpenCode config
 * (explicit denies); this is detection: poll pending permission requests and open forms
 * (the question tool and any MCP elicitation surface as forms) and reject/cancel them. */
import type { OpenCodeClient } from "@opencode/client"

export class Watchdog {
  humanInputBlocked = 0
  private timer: ReturnType<typeof setInterval> | undefined
  private readonly handled = new Set<string>()
  private readonly events: Array<{ at: number; kind: "permission" | "form"; detail: unknown }> = []
  private polling = false

  constructor(
    private readonly client: OpenCodeClient,
    private readonly sessionID: string,
    private readonly directory: string,
    private readonly pollMs: number,
    private readonly note: (text: string) => void,
  ) {}

  start(): void {
    this.timer = setInterval(() => { void this.poll() }, this.pollMs)
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
  }

  report() {
    return { humanInputBlocked: this.humanInputBlocked, events: this.events }
  }

  async poll(): Promise<void> {
    if (this.polling) return
    this.polling = true
    try {
      const pending = await this.client.permission.list({ sessionID: this.sessionID }).catch(() => [] as any[])
      for (const request of (Array.isArray(pending) ? pending : (pending as any)?.data ?? []) as any[]) {
        if (this.handled.has(request.id)) continue
        this.handled.add(request.id)
        this.humanInputBlocked++
        this.events.push({ at: Date.now(), kind: "permission", detail: { action: request.action, resources: request.resources } })
        this.note(`watchdog rejected permission request: ${request.action}`)
        await this.client.permission.reply({ sessionID: this.sessionID, requestID: request.id, decision: "reject",
          message: "Automated benchmark run: no human is available. Continue without this action." } as any).catch((error: unknown) =>
          this.note(`permission reject failed: ${String(error)}`))
      }
      const forms = await this.client.session.form.list({ sessionID: this.sessionID }).catch(() => [] as any[])
      for (const form of (Array.isArray(forms) ? forms : (forms as any)?.data ?? []) as any[]) {
        if (this.handled.has(form.id) || (form.status && form.status !== "pending" && form.status !== "open")) continue
        this.handled.add(form.id)
        this.humanInputBlocked++
        this.events.push({ at: Date.now(), kind: "form", detail: { title: form.title } })
        this.note(`watchdog cancelled form: ${form.title ?? form.id}`)
        await this.client.session.form.cancel({ sessionID: this.sessionID, formID: form.id,
          message: "Automated benchmark run: no human is available. Decide yourself and continue." } as any).catch((error: unknown) =>
          this.note(`form cancel failed: ${String(error)}`))
      }
    } finally {
      this.polling = false
    }
  }
}
