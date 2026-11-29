/** Per-session metrics from OpenCode V2 events. Token semantics follow the host's TokenUsageInfo:
 * input = uncached input, cache.read = cached input, cache.write = input written to cache,
 * output and reasoning reported separately (both billed as output). Verify against the
 * provider dashboard in the smoke run (PLAN_prereqs.md P10). */
export type Tokens = { input: number; output: number; reasoning: number; cacheRead: number; cacheWrite: number }

export type Metrics = {
  steps: number
  failedSteps: number
  tokens: Tokens
  /** Our cost from the pricing table. */
  costUSD: number
  /** Sum of the host's own per-step cost, for cross-checking. */
  hostCostUSD: number
  /** Largest single-request prompt size seen (input + cache read + cache write). */
  maxPromptTokens: number
  compactions: number
  retries: number
  toolCalls: Record<string, number>
  toolFailures: number
  firstEventAt?: number
  lastStepAt?: number
}

export function emptyMetrics(): Metrics {
  return { steps: 0, failedSteps: 0, tokens: { input: 0, output: 0, reasoning: 0, cacheRead: 0, cacheWrite: 0 },
    costUSD: 0, hostCostUSD: 0, maxPromptTokens: 0, compactions: 0, retries: 0, toolCalls: {}, toolFailures: 0 }
}

const num = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : 0)

export function costOf(t: Tokens, p: { inputPerM: number; cachedPerM: number; outputPerM: number }): number {
  // OpenAI has no separate cache-write price; written tokens are billed as ordinary input.
  return ((t.input + t.cacheWrite) * p.inputPerM + t.cacheRead * p.cachedPerM + (t.output + t.reasoning) * p.outputPerM) / 1_000_000
}

/** Total tokens counted against a token budget: everything the model processed and produced. */
export function budgetTokens(t: Tokens): number {
  return t.input + t.cacheRead + t.cacheWrite + t.output + t.reasoning
}

/**
 * `main` is false for subagent events: they are billed and must count towards tokens/cost, but the
 * step/tool counts in the report describe the main session only.
 */
export function observe(m: Metrics, event: any, pricing: { inputPerM: number; cachedPerM: number; outputPerM: number },
                        main = true): void {
  const at = num(event?.created) || Date.now()
  m.firstEventAt ??= at
  const data = event?.data ?? {}
  switch (event?.type) {
    case "session.step.ended":
    case "session.step.failed": {
      if (main) {
        if (event.type === "session.step.ended") m.steps++
        else m.failedSteps++
        m.lastStepAt = at
      }
      const t = data.tokens
      if (t) {
        const step: Tokens = { input: num(t.input), output: num(t.output), reasoning: num(t.reasoning),
          cacheRead: num(t.cache?.read), cacheWrite: num(t.cache?.write) }
        m.tokens.input += step.input; m.tokens.output += step.output; m.tokens.reasoning += step.reasoning
        m.tokens.cacheRead += step.cacheRead; m.tokens.cacheWrite += step.cacheWrite
        m.maxPromptTokens = Math.max(m.maxPromptTokens, step.input + step.cacheRead + step.cacheWrite)
      }
      m.hostCostUSD += num(data.cost)
      m.costUSD = costOf(m.tokens, pricing)
      break
    }
    case "session.compaction.ended": if (main) m.compactions++; break
    case "session.retry.scheduled": m.retries++; break
    case "session.tool.called": {
      if (!main) break
      const name = typeof data.name === "string" ? data.name : typeof data.tool === "string" ? data.tool : "unknown"
      m.toolCalls[name] = (m.toolCalls[name] ?? 0) + 1
      break
    }
    case "session.tool.failed": if (main) m.toolFailures++; break
  }
}
