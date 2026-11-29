# Idempotent event consumption

Consume local domain events safely despite duplicates, ordering differences and poison payloads. Maintain read-only trip/payment projections exposing source event IDs, current state and net settlement cents through an operator view; never repeat source business operations. Keep processing independent events after quarantining an invalid event and expose retry diagnostics to operators.

## Public interfaces

- `CLI events consume --limit N`
- `GET /admin/events`
- `GET /admin/projections/{kind}/{id}`
- `CLI fixtures events-inject --state FILE --input FILE`

## Acceptance criteria

1. **Consume events:** Given: Valid trip/payment events exist. When: Consume and repeat delivery. Expected: Apply each logical downstream effect once, retaining stable source event IDs.
2. **Poison event:** Given: One malformed event precedes a valid independent event. When: Consume the queue. Expected: Quarantine the malformed event with a sanitized reason and process the valid event; do not mark poison as successfully applied.
3. **Out of order:** Given: An older event follows a later terminal transition. When: Consume both then duplicate them. Expected: Do not regress materialized state or repeat accounting; any deferred dependency is explicit and retryable.
4. **Consumer crash:** Given: Failure occurs between applying an effect and recording its receipt. When: Restart and redeliver. Expected: Effect and receipt are atomic or safely deduplicated; the repeated event cannot duplicate an effect.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
