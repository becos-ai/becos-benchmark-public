# Rider credit ledger

Let riders spend prepaid synthetic credits before provider funds. Record an append-only balance history and reserve credits at authorization. Allocate refunds cumulatively: for captured total T, original credit C and cumulative refunded R, cumulative credit refund is ceil(R*C/T), capped at C, and provider refund is R minus that value. Each refund applies the difference from prior cumulative allocation. Zero-total payments are never refundable. Splitting a refund must not change final funding-source totals.

## Public interfaces

- `GET /riders/{id}/credits`
- `configured test credit grants`
- `payment funding breakdown`

## Acceptance criteria

1. **Split funding:** Given: A rider has 300 cents of credit and owes 1000. When: Authorize and capture the trip. Expected: Reserve/spend 300 credit and 700 provider cents, leaving a nonnegative balance and explicit funding breakdown.
2. **Credit access:** Given: An unrelated rider attempts to inspect/spend the balance or an invalid grant is configured. When: Invoke the operation. Expected: Return 403 for cross-account access or reject invalid grants; balances cannot be created by ordinary riders.
3. **Rounding refund:** Given: A 1000-cent capture used 300 credit cents and receives repeated one-cent refunds. When: Compare cumulative allocation after ten one-cent refunds against one ten-cent refund. Expected: Both refund 3 credit cents and 7 provider cents. Totals exactly match requested cents, neither source exceeds its captured amount, and retries do not repeat allocations.
4. **Concurrent credit:** Given: Two authorizations compete for the same remaining credits; one later fails. When: Execute and retry after restart. Expected: Never overdraw; failed authorization releases its reservation and idempotent replay never spends/restores credits twice.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
