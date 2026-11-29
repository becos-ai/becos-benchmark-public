# Post-trip ratings

Allow the rider and assigned driver to rate each other after trip completion, integer 1–5, once per author/target/trip. Permit edits for 24 hours and expose count/mean with deterministic rounding.

## Public interfaces

- `POST /trips/{id}/ratings`
- `PATCH /ratings/{id}`
- `rating summary views`

## Acceptance criteria

1. **Rating summary:** Given: A completed trip has rider and driver ratings. When: Submit valid ratings and read summaries. Expected: Create separate directional ratings; report correct count and mean rounded half up to two decimals.
2. **Invalid rating:** Given: An unrelated actor, incomplete trip or noninteger/out-of-range score. When: Submit a rating. Expected: Return 403, 409 or 422 respectively with no aggregate change.
3. **Edit window:** Given: A rating is edited at 24 hours minus one second and exactly 24 hours. When: Submit the edits in separate fixtures. Expected: Allow before expiry, reject at expiry; an allowed edit changes the aggregate without increasing count.
4. **Rating privacy:** Given: An account is later anonymized and duplicate rating requests replay after restart. When: Read summaries and retry creation. Expected: Preserve valid anonymous aggregates, prevent duplicate ratings and expose no deleted contact data.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
