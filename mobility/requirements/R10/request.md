# Expiring fare quotes

Generate rider-owned fare quotes for pickup/dropoff. Initially use base 200 cents plus 100 cents/km, minimum 300 cents, USD, and a five-minute expiry. Pin the inputs and price used for each quote.

## Public interfaces

- `POST /quotes`
- `GET /quotes/{id}`

## Acceptance criteria

1. **Quote price:** Given: Pickup (0,0), dropoff (0,0.01), fixed clock and default pricing. When: Create a quote. Expected: Return USD total_cents=311, rounded distance_m=1112 and expires_at=now+300s; price uses unrounded geodesic distance and decimal half-up cents.
2. **Invalid route:** Given: Coordinates invalid or pickup equals dropoff. When: Request a quote. Expected: Return 422 without creating a quote; missing authentication returns 401.
3. **Quote ownership:** Given: Two authenticated riders. When: Read the first rider's quote with the second's token. Expected: Return 403; owner lookup returns the same pinned price after restart.
4. **Expiry:** Given: A quote has reached its expires_at instant. When: Read the quote and attempt future booking use. Expected: Lookup may show the expired quote, but expired=true and any booking use must fail; it remains usable strictly before expiry.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
