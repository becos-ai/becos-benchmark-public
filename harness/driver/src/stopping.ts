import type { Outcome } from "./spec.ts"

export type TurnEnd = { kind: "succeeded" | "failed" | "interrupted"; detail?: unknown }

/** A budget request racing with natural completion must not create another session. */
export function stoppedOutcome(end: TurnEnd, budgetHit?: string): Outcome {
  if (end.kind === "succeeded") return "finished"
  if (end.kind === "failed") return "execution_failed"
  return budgetHit ? "budget_split" : "execution_failed"
}
