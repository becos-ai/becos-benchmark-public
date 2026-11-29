# Multiple-stop journeys

Allow one to five ordered intermediate stops. Price the sum of route-leg geodesic distances and let the assigned driver advance stops sequentially. Do not complete before every required stop has been reached.

## Public interfaces

- `quote stops field`
- `POST /trips/{id}/stops/{index}/arrive`
- `trip progress view`

## Acceptance criteria

1. **Multi stop:** Given: A route has two intermediate stops. When: Quote, book, start and mark each stop reached in order. Expected: Fare uses all legs and trip progress exposes ordered stops; completion succeeds after the final required stop.
2. **Bad stops:** Given: More than five stops, malformed coordinates or invalid stop index. When: Submit route or arrival. Expected: Return 422; no partial route/progress update occurs.
3. **Stop order:** Given: A driver tries to reach stop 2 before stop 1. When: Advance progress then replay a legitimate arrival. Expected: Out-of-order advance returns 409; identical arrival replay is harmless and does not skip another stop.
4. **Restart stops:** Given: A trip stops after reaching its first intermediate stop. When: Restart and continue. Expected: Persist progress and pinned quote; completion before remaining stops returns 409.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
