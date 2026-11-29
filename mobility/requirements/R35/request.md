# Driver earnings and payouts

Calculate each trip's cumulative driver entitlement as 80 percent of its net settled charges (credit plus provider funding minus successful refunds), rounded half up once on that cumulative amount. Ledger adjustments are changes in entitlement, not independently rounded percentages of refunds. Produce idempotent positive payout batches. Refunds after payout create adjustments without rewriting completed payouts; negative balances carry forward and are offset against later earnings, never sent as negative provider payouts.

## Public interfaces

- `GET /drivers/{id}/earnings`
- `operator payout batch commands`
- `driver payout history`

## Acceptance criteria

1. **Earnings:** Given: A completed trip settled 1000 cents and a cancellation settled 100. When: Compute earnings and pay a batch. Expected: Driver earns 800 and 80 cents respectively; batch total is 880 with one item per eligible earning.
2. **Payout access:** Given: A driver tries to pay itself or inspect another driver's earnings. When: Invoke protected operations. Expected: Return 403; amounts from unsettled/failed payments are not payable.
3. **Late refund:** Given: A fully paid-out 1000-cent trip later refunds 250 cents, with no other earnings. When: Build the next payout batch, then add 300 cents of driver entitlement from later work. Expected: Record a -200-cent adjustment without a negative provider payout; later pay 100 cents. Preserve the original completed payout and audit. For a 3-cent net trip refunded down to 2 cents, entitlement stays 2 cents, so the adjustment is zero.
4. **Payout retry:** Given: Provider payout succeeds but acknowledgment is interrupted. When: Restart and retry the same batch. Expected: Reuse the same payout identity; do not pay twice or lose the outstanding adjustment.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
