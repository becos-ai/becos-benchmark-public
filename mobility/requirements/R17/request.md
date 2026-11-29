# Fake-provider authorization and capture

Integrate a deterministic fake payment provider. Riders explicitly authorize trip charges; capture is allowed only for a completed fare or a cancelled trip's fee and never above the authorized amount. Cancellation captures only its fee and releases unused authorization. Each operation has a stable identity; unknown provider outcomes stay pending reconciliation, not automatically failed. No external payment calls are permitted.

## Public interfaces

- `POST /trips/{id}/payments/authorize`
- `POST /payments/{id}/capture`
- `GET /payments/{id}`

## Acceptance criteria

1. **Payment lifecycle:** Given: A rider owns a trip and the fake provider approves. When: Authorize, complete the trip, then capture. Expected: Record provider/payment IDs and capture the accepted fare once in USD cents.
2. **Early capture:** Given: A trip is requested, assigned or in_progress. When: Try capturing or accessing another rider's payment. Expected: Reject premature capture with 409 and unrelated access with 403; do not charge.
3. **Cancel fee:** Given: A trip was cancelled with a 100-cent fee or no fee. When: Authorize/capture its settlement. Expected: Capture only the cancellation fee; a zero-fee cancellation produces no nonzero charge.
4. **Provider failure:** Given: The fake provider declines or repeats a request. When: Authorize/capture again with the same operation key. Expected: A decline records no successful charge; retries reuse the provider operation identity and cannot double capture.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
