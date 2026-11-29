# Deterministic driver dispatch

Offer a requested trip to the nearest eligible driver within 5 km. Reserve that driver for one outstanding offer. Make repeated dispatch requests safe and expose the active offer to its rider and driver.

## Public interfaces

- `POST /trips/{id}/dispatch`
- `GET /drivers/{id}/offers`
- `GET /trips/{id}`

## Acceptance criteria

1. **Dispatch:** Given: A requested trip and eligible drivers at distinct distances. When: Dispatch as its rider. Expected: Create one 30-second offer for the nearest driver and reserve that driver.
2. **Unauthorized dispatch:** Given: A different rider or an unknown trip. When: Request dispatch. Expected: Return 403 or 404 respectively; no offer or reservation is created.
3. **Deterministic tie:** Given: Two equally distant eligible drivers. When: Dispatch the trip repeatedly. Expected: Choose the smaller opaque ID; all repeats return the same active offer without extending its deadline.
4. **No driver:** Given: All drivers are absent, stale, busy or already reserved. When: Dispatch. Expected: Return 409 code=no_driver_available; keep the trip requested and do not fabricate an assignment.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
