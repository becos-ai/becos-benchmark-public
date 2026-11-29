# Safety incident workflow

Let trip participants file safety incidents and support operators review/resolve them. Restrict sensitive narratives to the reporter and authorized support. Resolution may suspend an account only through the audited suspension workflow.

## Public interfaces

- `POST /trips/{id}/incidents`
- `GET /incidents/{id}`
- `POST /admin/incidents/{id}/resolve`

## Acceptance criteria

1. **Incident workflow:** Given: A participant reports a nonempty bounded narrative. When: Support reviews and resolves with a reason. Expected: Persist submitted/reviewed/resolved history and audit the support actor; reporter can read permitted status.
2. **Incident access:** Given: An unrelated user or finance-only operator requests the narrative. When: Read/resolve the incident. Expected: Return 403; empty/oversized narratives return 422 rather than truncation.
3. **Resolution replay:** Given: Support resolves an incident with a suspension action. When: Repeat identical resolution then submit an incompatible one. Expected: Identical replay is harmless; incompatible terminal change returns 409 without a second suspension/action.
4. **Privacy recovery:** Given: Incident resolution is interrupted or reporter is anonymized. When: Restart and inspect authorized views. Expected: Retain auditable safety status, protect narratives and avoid orphaned/duplicated suspension effects.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
