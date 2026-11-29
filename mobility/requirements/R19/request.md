# Partial and full refunds

Refund captured payments in whole or in part, using idempotent refund operation keys. Total successful refunds must never exceed captured funds, including concurrent requests and provider retries.

## Public interfaces

- `POST /payments/{id}/refunds`
- `GET /payments/{id}/refunds`

## Acceptance criteria

1. **Partial refunds:** Given: A payment captured 1000 cents. When: Refund 300 then 700 with distinct keys. Expected: Persist two refunds totaling 1000; report remaining_refundable_cents=0.
2. **Invalid refund:** Given: Amount is zero, negative, noninteger or exceeds refundable funds. When: Request a refund. Expected: Return 422 for invalid amount or 409 for insufficient refundable balance; unauthorized actors receive 403.
3. **Refund replay:** Given: A refund key already succeeded. When: Repeat identical payload then change its amount. Expected: Identical replay returns the same refund; changed payload returns 409 without another provider call/effect.
4. **Concurrent refunds:** Given: A 1000-cent payment receives two concurrent 700-cent refunds. When: Process with one simulated provider failure and retry. Expected: Never refund above 1000; failed refunds do not consume available funds permanently; committed refund state survives restart.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
