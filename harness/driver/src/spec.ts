/** The session spec the orchestrator writes for one driver run. Paths are container paths. */
export type SessionSpec = {
  runID: string
  /** Executable of the OpenCode V2 binary. */
  opencodeBin: string
  /** Repository the agent works in (session location). */
  directory: string
  /** Per-session state root: HOME, XDG dirs, and the OpenCode config live under it. */
  stateDir: string
  /** Where events.jsonl and summary.json are written. */
  outDir: string
  /** opencode.json content written to <stateDir>/config/opencode/opencode.json. */
  opencodeConfig: Record<string, unknown>
  /** Optional plugin env file content, written next to opencode.json as oc-codecollab.env. */
  pluginEnv?: string | null
  model: { providerID: string; id: string; variant?: string }
  prompt: string
  /** Extra environment for the OpenCode server (secrets are passed by the caller's env, not here). */
  env?: Record<string, string>
  /** Names of caller env vars to forward to the server (e.g. OPENROUTER_API_KEY, HTTPS_PROXY). */
  forwardEnv?: string[]
  /** Destination variable -> caller variable NAME. Never contains secret values. */
  secretEnv?: Record<string, string>
  /** Fail-closed capture/ingestion barrier, executed before the private host is stopped. */
  captureGate?: { python: string; script: string; pluginDir: string; timeoutMs: number }
  watchdog: { idleMs: number; hardMs: number; pollMs: number; startupMs: number }
  /** Phase 3/4: stop at the first step boundary where a limit is exceeded. Null = no budget. */
  budget: { maxSteps?: number; maxTokens?: number } | null
  /** Phase C: prompt sent after a budget stop, in the same session and before the capture gate; its
   * reply is saved as handoff.md. Its steps are not part of the budget and are reported separately. */
  wrapupPrompt?: string | null
  /** Interrupt the wrap-up turn after this many steps (it should need one: no tools). Null = no cap. */
  wrapupMaxSteps?: number | null
  /** Expected plugin id to be active (checked before the prompt); omit to skip the check. */
  expectPlugin?: string | null
  pricing: { inputPerM: number; cachedPerM: number; outputPerM: number }
}

export type Outcome =
  | "finished"            // the turn ended on its own (grading decides resolved/unresolved)
  | "budget_split"        // stopped by the step/token budget
  | "stalled_idle"        // no step activity for idleMs (requests waiting for a human are rejected by the
                          // watchdog and counted in summary.humanInputBlocked, not a separate outcome)
  | "hard_timeout"        // session exceeded hardMs
  | "execution_failed"    // the host reported the execution failed (provider error etc.)
  | "harness_error"       // the driver itself failed

export function readSpec(text: string): SessionSpec {
  const spec = JSON.parse(text) as SessionSpec
  for (const key of ["runID", "opencodeBin", "directory", "stateDir", "outDir", "prompt"] as const) {
    if (typeof spec[key] !== "string" || !spec[key]) throw new Error(`spec.${key} is required`)
  }
  if (!spec.model?.providerID || !spec.model?.id) throw new Error("spec.model is required")
  if (!spec.watchdog) throw new Error("spec.watchdog is required")
  if (!spec.pricing) throw new Error("spec.pricing is required")
  for (const [target, source] of Object.entries(spec.secretEnv ?? {})) {
    if (!/^[A-Z_][A-Z0-9_]*$/.test(target) || !/^[A-Z_][A-Z0-9_]*$/.test(source)) throw new Error("invalid secret env name")
  }
  if (spec.captureGate && !spec.expectPlugin) throw new Error("capture gate requires the plugin")
  if (spec.wrapupMaxSteps != null && !(Number.isInteger(spec.wrapupMaxSteps) && spec.wrapupMaxSteps > 0)) {
    throw new Error("spec.wrapupMaxSteps must be a positive integer")
  }
  return spec
}
