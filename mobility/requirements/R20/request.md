# Itemized receipts

Expose rider receipts showing the fare calculation, cancellation charges, captured amount, refunds and remaining net paid. Keep cents consistent with recorded financial events, not today's pricing configuration.

## Public interfaces

- `GET /trips/{id}/receipt`

## Acceptance criteria

1. **Receipt:** Given: A completed paid trip with a partial refund. When: Read its receipt. Expected: Itemized amounts sum to captured cents; net_paid_cents equals captured minus successful refunds in USD.
2. **Receipt access:** Given: An unrelated rider or unauthenticated caller. When: Read another trip's receipt. Expected: Return 403 or 401 and disclose no financial details.
3. **Cancelled receipt:** Given: A trip has only a 100-cent cancellation charge. When: Read receipt before/after refund. Expected: Show cancellation rather than a full fare; preserve charged/refunded/net totals.
4. **Historical price:** Given: A receipt exists and future pricing rules change. When: Restart then read the receipt. Expected: Retain the original price components and totals; new discounts/surge must not retrospectively rewrite it.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
