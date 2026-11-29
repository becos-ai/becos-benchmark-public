# Signed asynchronous payment callbacks

Handle signed provider callbacks containing event IDs and payment state changes. Verify HMAC-SHA256 over the exact request bytes. Callback amounts describe provider-funded cents, not internal credit funding; before credits exist these equal the whole settlement. Accept duplicate/out-of-order delivery without duplicate charges, credit effects or state regression.

## Public interfaces

- `POST /providers/payments/callbacks`
- `GET /payments/{id}`

## Acceptance criteria

1. **Signed callback:** Given: A completed trip has an authorized known payment and a valid synthetic provider signature. When: Deliver a captured event for the exact provider-funded settlement amount. Expected: Persist captured state and one corresponding financial effect, including any reserved internal credit once; acknowledge the event. A validly signed capture for an unready trip or mismatched provider amount/currency returns 409 provider_state_conflict without a new local charge.
2. **Invalid signature:** Given: An invalid/missing signature or altered body. When: Deliver the callback. Expected: Return 401 before mutation; malformed event shape returns 422 after valid signature verification.
3. **Duplicate order:** Given: Captured is delivered before authorized, then both repeat. When: Process all events. Expected: Do not regress captured to authorized or double apply effects; a reused event ID with different bytes returns 409.
4. **Callback restart:** Given: Callback processing is interrupted during its database transaction. When: Restart and redeliver. Expected: Event receipt, payment state and financial effect commit together or not at all; the retry converges once.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
