# Due-time scheduled dispatch

Dispatch scheduled rides starting five minutes before pickup. Use the existing eligibility rules, retry unavailable drivers until pickup plus ten minutes, then mark unfulfilled. Recovery must not create duplicate trips.

## Public interfaces

- `CLI schedules dispatch`
- `CLI recover`
- `GET /scheduled-rides/{id}`

## Acceptance criteria

1. **Due dispatch:** Given: A scheduled ride is five minutes from pickup and an eligible driver exists. When: Run scheduled dispatch. Expected: Create/link one ordinary trip and its offer, preserving schedule identity and ownership.
2. **Not due:** Given: A scheduled ride is more than five minutes from pickup or already cancelled. When: Run dispatch. Expected: Create no trip or reservation and leave its status coherent.
3. **Retry window:** Given: No driver exists until pickup plus ten minutes. When: Run dispatch at and beyond the cutoff. Expected: Permit attempts through the inclusive ten-minute cutoff; afterward mark unfulfilled without charging the rider.
4. **Scheduled recovery:** Given: Dispatch is interrupted after linking a trip. When: Restart and invoke recovery/dispatch repeatedly. Expected: Reuse the same trip and offer lifecycle; do not book or reserve twice.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
