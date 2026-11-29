# Provider outage circuit breaker

Protect fake-provider calls with a persisted circuit breaker: three consecutive transient failures open for sixty seconds; one half-open probe is allowed afterward. Never convert unknown payment outcomes into new financial operations.

## Public interfaces

- `fake-provider adapter policy`
- `operator provider health diagnostics`

## Acceptance criteria

1. **Circuit open:** Given: Three consecutive transient provider failures occur. When: Attempt a fourth independent operation. Expected: Open the circuit; fail fast with 503 without making another provider call and retain safe pending state.
2. **Decline not outage:** Given: Provider returns a legitimate card decline or malformed policy is supplied. When: Process declines/configuration. Expected: Business declines do not count as transient outages; invalid breaker thresholds/timeouts are rejected.
3. **Half open:** Given: Clock reaches open_until exactly and concurrent operations arrive. When: Allow a probe. Expected: Permit at most one probe; success closes/reset counters, transient failure reopens for sixty seconds.
4. **Unknown outcome:** Given: A capture timed out after possible provider acceptance and service restarts. When: Recover after the breaker permits calls. Expected: Reuse/reconcile the original operation ID; never issue an independent second capture or refund merely because the circuit changed.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
