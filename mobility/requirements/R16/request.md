# Retry-safe booking commands

Add Idempotency-Key to trip creation, scoped by authenticated rider and endpoint. Retain records for 24 hours; bind each key to a canonical request payload. Do not replay a completed action as a new booking.

## Public interfaces

- `POST /trips with Idempotency-Key`

## Acceptance criteria

1. **Replay booking:** Given: A rider submits a booking with a key. When: Repeat the identical request before and after restart. Expected: Return the same trip ID/result and do not consume another quote or create another trip.
2. **Payload mismatch:** Given: A key was used with one quote. When: Reuse it with another quote. Expected: Return 409 code=idempotency_conflict and preserve both original booking and second quote.
3. **Key scope:** Given: Two riders each own a quote. When: Use the same key value in their separate requests. Expected: Each gets its own result; keys cannot expose another rider's response. At exactly 24 hours the key expires, but quote single-use rules still apply.
4. **Concurrent replay:** Given: Two identical keyed requests race. When: Submit them concurrently. Expected: Create one trip and one committed idempotency result; interrupted storage commits leave both or neither.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
