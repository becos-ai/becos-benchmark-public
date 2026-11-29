# Cancellation and driver release

Allow riders to cancel before a trip starts. Requested trips cancel free; assigned trips cancelled at least 120 seconds after acceptance incur 100 cents, otherwise zero. Drivers may cancel assigned trips without charging riders. Trip responses include cancellation_actor_id and cancellation_rule, both null before cancellation. Record the cancelling principal's ID and rule requested_free, rider_before_grace, rider_after_grace or driver_free. Replays retain the original actor, rule, fee and cancellation time.

## Public interfaces

- `POST /trips/{id}/cancel`
- `GET /trips/{id}`

## Acceptance criteria

1. **Rider cancel:** Given: A requested trip with or without an outstanding offer. When: Its rider cancels twice. Expected: Persist cancelled with zero fee; release every reservation, retain the original cancellation time and make the repeat harmless.
2. **Forbidden cancel:** Given: A trip is in_progress/completed or caller is unrelated. When: Request cancellation. Expected: Return 409 for forbidden state or 403 for unrelated actor; preserve trip and driver state.
3. **Fee boundary:** Given: An assigned trip. When: Rider cancels at 119 seconds and, in an independent fixture, at 120 seconds. Expected: Charge zero before the inclusive 120-second boundary and 100 cents at it. cancellation_actor_id equals the cancelling rider's ID; cancellation_rule is rider_before_grace at 119 seconds and rider_after_grace at 120 seconds. Preserve this metadata on replay and restart.
4. **Driver cancel:** Given: An assigned driver cancels then the service restarts. When: Inspect rider charge and driver eligibility. Expected: Trip remains cancelled, fee is zero and driver is no longer reserved/busy; future payment integration must not charge twice.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
