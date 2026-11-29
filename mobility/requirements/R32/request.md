# Scheduled-ride fare guarantees

Guarantee the fare accepted when a scheduled ride is created. Dispatch must not reprice it. An explicit route/category amendment requires a new accepted quote; cancellation remains governed by the applicable booking state.

## Public interfaces

- `scheduled booking quote_id`
- `scheduled amendment`
- `scheduled trip receipt`

## Acceptance criteria

1. **Guaranteed price:** Given: A scheduled ride accepted a quote before a later surge. When: Dispatch and complete after the surge. Expected: Charge the accepted scheduled price; record its original components in the resulting receipt.
2. **Expired acceptance:** Given: A rider attempts to create a schedule using an already expired quote. When: Submit the schedule. Expected: Reject with 409; accepting while valid locks the fare beyond the quote's later expiry.
3. **Scheduled amendment:** Given: A schedule is amended with a valid new quote. When: Accept the amendment before dispatch. Expected: Replace the guaranteed fare once and preserve version checks; a failed amendment leaves the old guarantee intact.
4. **Restart guarantee:** Given: Scheduled dispatch/recovery runs repeatedly after policy changes. When: Inspect its linked trip and payment. Expected: Preserve one accepted price and one trip; do not apply demand pricing or capture a second time.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
