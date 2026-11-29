# Trip start and completion

Support assigned-to-in_progress-to-completed trip transitions by the assigned driver. Record timestamps, preserve the accepted fare and release the driver when the trip ends.

## Public interfaces

- `POST /trips/{id}/start`
- `POST /trips/{id}/complete`

## Acceptance criteria

1. **Complete trip:** Given: An assigned trip. When: Start and complete it using the assigned driver's token. Expected: Persist in_progress then completed, start/completion instants and pinned fare; release the driver.
2. **Invalid transition:** Given: A requested or already cancelled trip. When: Start or complete it. Expected: Return 409; a different driver receives 403 even if the transition would otherwise be valid.
3. **Repeat completion:** Given: A completed trip. When: Repeat completion at a later time. Expected: Return the original completed result; do not move timestamps or repeat financial/event side effects.
4. **Restart mid trip:** Given: A trip is in_progress. When: Restart then complete it. Expected: Retain the assignment and original start time; completion succeeds exactly once.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
