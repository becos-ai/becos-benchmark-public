# Configurable fair dispatch

Offer a fair-dispatch mode that ranks eligible drivers by longest idle time, then distance, then driver ID. Preserve nearest-driver mode as default; fairness changes ranking only, never eligibility or reservation guarantees.

## Public interfaces

- `dispatch policy configuration`
- `existing dispatch/search APIs`

## Acceptance criteria

1. **Fair selection:** Given: Two eligible drivers differ in idle time and distance. When: Enable fair mode and dispatch. Expected: Choose the longest-idle driver; ties use unrounded distance then opaque ID.
2. **Invalid policy:** Given: Dispatch mode unknown or settings malformed. When: Load policy. Expected: Reject configuration atomically; nearest mode remains the default for configurations without a mode.
3. **Eligibility before rank:** Given: The longest-idle driver is stale, suspended, off shift or capacity-ineligible. When: Dispatch in fair mode. Expected: Exclude that driver before ranking; apply every existing eligibility/reservation rule.
4. **Fair race:** Given: Concurrent trips target the same top-ranked driver and the service restarts. When: Resolve dispatch and recover. Expected: Maintain one reservation/active trip per driver; persisted idle timestamps and tie-breaking produce deterministic results.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
