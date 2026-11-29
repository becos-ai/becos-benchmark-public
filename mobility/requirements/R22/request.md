# Transactional domain-event outbox

Publish trip/payment domain events reliably using a transactional outbox and deterministic local delivery adapter. Persist state changes and their event intents atomically; retry delivery without inventing new event IDs.

## Public interfaces

- `CLI events deliver --limit N`
- `GET /admin/events`
- `CLI fixtures events-inspect --state FILE`

## Acceptance criteria

1. **Event intent:** Given: A trip completes or a payment captures. When: Commit the domain operation and invoke delivery. Expected: Create one stable event intent per committed transition; mark successful delivery without changing business state.
2. **Failed domain operation:** Given: A forbidden transition or transaction rollback occurs. When: Inspect delivery through the public test adapter. Expected: No event is delivered for an uncommitted transition; invalid delivery limits are rejected.
3. **Delivery retry:** Given: The adapter fails then succeeds for the same event. When: Invoke delivery repeatedly. Expected: Retain the intent and event ID until success; retry uses the same bytes/identity rather than a new business event.
4. **Crash after send:** Given: The adapter receives an event but local acknowledgment is interrupted. When: Restart and deliver again. Expected: At-least-once redelivery is permitted with the same ID; no domain operation is repeated and pending events are not lost.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
