# Eligible nearby driver search

Find online eligible drivers within a requested radius of pickup. Exclude stale/missing locations and invalid vehicles. Sort by distance, then opaque driver ID for exact ties.

## Public interfaces

- `GET /drivers/nearby?lat=&lon=&radius_m=`

## Acceptance criteria

1. **Nearby search:** Given: Several online/offline drivers with known locations. When: Search as an authenticated rider. Expected: Return only online drivers with eligible vehicles and fresh locations, ordered by distance then driver ID.
2. **Invalid search:** Given: Radius is nonpositive or coordinates invalid. When: Search nearby. Expected: Return 422; require a rider/admin principal rather than exposing driver search anonymously.
3. **Radius boundary:** Given: A driver's unrounded geodesic distance equals the configured radius. When: Search at that inclusive boundary. Expected: Include the driver; a strictly greater distance is excluded without rounding it into range.
4. **Availability change:** Given: A matching driver's location becomes stale or its vehicle becomes inactive. When: Repeat search. Expected: Exclude it immediately; an empty match set is 200 with an empty list, not 404.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
