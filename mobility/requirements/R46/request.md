# Configurable API rate limits

Add per-principal, per-route fixed-window rate limits with configurable positive counts and window seconds. Health and verified provider callbacks are exempt. Rejection must precede business effects and return a deterministic retry_after_seconds.

## Public interfaces

- `rate-limit policy configuration`
- `HTTP 429 responses`

## Acceptance criteria

1. **Rate limit:** Given: A principal reaches its configured route limit. When: Submit another request within the fixed window. Expected: Return 429 with remaining wait rounded up to whole seconds; create no trip/payment side effect.
2. **Limit config:** Given: Count/window are nonpositive or route policy invalid. When: Load configuration. Expected: Reject it before activation; health and correctly verified callbacks remain exempt even under exhausted user limits.
3. **Window scope:** Given: Two principals or two independently configured routes share a clock. When: Reach one limit then cross its next fixed-window boundary. Expected: Do not consume another principal/route's budget; reset allowance at the exact boundary.
4. **Restart limit:** Given: A limit is exhausted, the process restarts and simultaneous requests arrive. When: Retry in the same window. Expected: Persist the consumed budget and enforce atomic counting; restart/concurrency cannot create unlimited allowance.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
