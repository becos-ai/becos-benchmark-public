# Book a quoted trip

Let a rider create a trip from a valid unused quote. Persist the accepted quote price and ownership. Booking does not automatically dispatch until an explicit dispatch request.

## Public interfaces

- `POST /trips`
- `GET /trips/{id}`

## Acceptance criteria

1. **Booking:** Given: A rider owns an unexpired unused quote. When: Create a trip and inspect it after restart. Expected: Return a requested trip with pinned route/fare and that rider; no driver is assigned yet.
2. **Wrong quote:** Given: The quote is unknown, expired or owned by someone else. When: Attempt booking. Expected: Return 404 for absent, 409 for expired, 403 for another owner; create no trip.
3. **Single use:** Given: A quote already created a trip. When: Submit a second non-idempotent booking using that quote. Expected: Return 409 and keep exactly one trip.
4. **Transaction:** Given: Inject a storage failure while booking and consuming a quote. When: Retry after the failure clears. Expected: No half-created trip or consumed-without-trip quote remains; one subsequent booking can succeed.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
