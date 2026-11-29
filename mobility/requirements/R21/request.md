# Concurrent acceptance invariants

Harden dispatch and acceptance against concurrent requests. At most one driver may win a trip and at most one active trip may occupy a driver, including races across different trips.

## Public interfaces

- `POST /offers/{id}/accept`
- `POST /trips/{id}/dispatch`

## Acceptance criteria

1. **Accept race:** Given: Multiple acceptance attempts target the same eligible trip. When: Execute requests concurrently with controlled barriers. Expected: Exactly one assignment wins; losing incompatible attempts receive 409; repeated winner requests are harmless.
2. **Driver race:** Given: Two trips compete for one driver. When: Dispatch and accept concurrently. Expected: At most one active trip owns the driver; the losing trip is left in a coherent unassigned/requested state.
3. **Accept expiry race:** Given: An offer reaches its deadline while acceptance competes with expiry handling. When: Execute both operations under a fixed boundary clock. Expected: Apply the documented expiry boundary consistently; never leave a trip assigned to an expired/released reservation.
4. **Transaction failure:** Given: Inject failure after tentative assignment but before commit. When: Retry after restart. Expected: No half-assigned trip, orphan reservation or duplicate assignment remains.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
