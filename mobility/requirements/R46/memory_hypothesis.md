# R46: private diagnostic hypothesis

This is partly self-contained but touches request order, idempotency and callback reliability; current contract states exemptions explicitly.

This is a hypothesis, not ground truth about what the solver learned. After a run:
1. Locate relevant evidence in that arm's actual earlier sessions.
2. Determine whether it was recalled and used correctly.
3. Distinguish information inspectable in code/docs from session-only reasoning.
4. Report absent/stale/irrelevant recall and pure overhead too.
Never seed this note into memory, expose it to a solver, or select results by agreement.
