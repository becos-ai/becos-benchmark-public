# Offer acceptance, rejection and expiry

Let an offered driver accept or reject. Offers expire after 30 seconds; expired/rejected offers release reservations. Redispatch excludes drivers who rejected or expired for that trip until a new trip is created.

## Public interfaces

- `POST /offers/{id}/accept`
- `POST /offers/{id}/reject`
- `POST /trips/{id}/dispatch`

## Acceptance criteria

1. **Acceptance:** Given: The offered driver responds before expiry. When: Accept twice. Expected: First acceptance assigns the trip; identical repeats return the assigned result without extra side effects.
2. **Wrong driver:** Given: A driver is not the offer recipient. When: Accept or reject the offer. Expected: Return 403 and preserve the original offer/reservation.
3. **Offer expiry:** Given: The injected clock reaches the offer deadline exactly. When: Attempt acceptance then redispatch. Expected: Reject acceptance with 409, release the old reservation and choose another eligible driver.
4. **Rejection:** Given: The offered driver rejects twice. When: Redispatch, including after service restart. Expected: Repeat rejection is harmless; the rejecting driver remains excluded for this trip and is available for other trips.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
