# Categories and accessibility eligibility

Support basic, premium and accessible ride categories plus requested passenger count. Eligible vehicle category and capacity must agree across search, quotes, immediate and scheduled dispatch.

## Public interfaces

- `vehicle registration fields`
- `quote/booking category and passenger_count`
- `nearby-driver filters`

## Acceptance criteria

1. **Category match:** Given: Vehicles differ in category, accessibility and seats. When: Request an accessible three-passenger ride. Expected: Only an accessible vehicle with at least three seats can be offered; accepted quote retains requested category/count.
2. **Invalid category:** Given: Category unknown or passenger_count nonpositive/noninteger. When: Search or quote/book. Expected: Return 422; never silently substitute basic or truncate passenger count.
3. **Capacity boundary:** Given: Requested count equals vehicle capacity. When: Quote and dispatch immediately or on schedule. Expected: Allow equality; reject vehicles with one fewer seat consistently in both paths.
4. **Vehicle change:** Given: A driver changes to an ineligible vehicle before accepting. When: Accept an existing offer. Expected: Reject with 409 and release/reassign safely; do not complete assignment using stale eligibility.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
