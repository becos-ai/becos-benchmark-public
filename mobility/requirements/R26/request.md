# Schedule future rides

Support rider-owned scheduled bookings between 15 minutes and seven days ahead, inclusive. Store schedule as an instant, reject naive timestamps and allow cancellation before dispatch with no assignment fee.

## Public interfaces

- `POST /scheduled-rides`
- `GET /scheduled-rides/{id}`
- `POST /scheduled-rides/{id}/cancel`

## Acceptance criteria

1. **Schedule:** Given: A rider requests a valid route two hours ahead. When: Create and read a scheduled booking. Expected: Persist scheduled status, rider, route and UTC pickup instant; do not immediately reserve a driver.
2. **Invalid schedule:** Given: Timestamp is naive, in the past or route invalid. When: Create scheduled booking. Expected: Return 422 without consuming funds or reserving a driver.
3. **Schedule boundaries:** Given: Requests are exactly 15 minutes or seven days ahead. When: Create them and compare equivalent timezone-offset spellings. Expected: Accept both inclusive boundaries and normalize equivalent instants consistently; reject strictly outside the window.
4. **Scheduled cancel:** Given: A rider cancels an undispatched scheduled ride then restarts. When: Repeat cancellation and inspect state. Expected: Retain cancelled status with no dispatch/payment side effects; repeated cancellation is harmless and another rider is forbidden.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
