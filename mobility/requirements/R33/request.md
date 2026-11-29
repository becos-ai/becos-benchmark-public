# Promotional discounts

Support synthetic percentage promotions with a maximum discount, validity window and per-rider usage limit. Apply after demand pricing, never below zero. Reserve usage on booking, release on free pre-assignment cancellation and retain historical discount data.

## Public interfaces

- `configured promotion fixtures`
- `quote promotion_code`
- `receipt discount fields`

## Acceptance criteria

1. **Promotion:** Given: A valid 20-percent promotion capped at 100 cents applies to a 1000-cent pre-discount quote. When: Quote and book. Expected: Discount exactly 100 cents, charge 900 and record the code/rule snapshot.
2. **Invalid promotion:** Given: Code unknown, expired or exhausted for the rider. When: Request a promoted quote/booking. Expected: Return 422 for unknown code or 409 for ineligible usage; no reservation/discount is silently created.
3. **Usage race:** Given: Two bookings race for the rider's last allowed use. When: Submit with separate idempotency keys. Expected: At most one consumes the use; retrying its booking does not consume another use.
4. **Promotion refund:** Given: A promoted paid trip is partially refunded or a free requested booking cancelled. When: Inspect money and usage after restart. Expected: Refund never exceeds discounted captured funds; only free pre-assignment cancellation releases the reserved use.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
