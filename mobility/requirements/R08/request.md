# Fresh driver locations

Accept timestamped driver coordinates. Validate geography, reject future locations and ignore older updates. A location is fresh for 120 seconds, including the exact boundary.

## Public interfaces

- `PUT /drivers/{id}/location`
- `GET /drivers/{id}/location`

## Acceptance criteria

1. **Location update:** Given: An authenticated driver. When: Submit valid coordinates at the current instant and read them. Expected: Persist latitude, longitude and UTC timestamp; return fresh=true.
2. **Bad coordinates:** Given: Latitude exceeds 90, longitude exceeds 180, or timestamp is naive/future. When: Submit a location update. Expected: Return 422 and preserve any prior valid location.
3. **Freshness boundary:** Given: A location was recorded at T. When: Read at T+120s and T+121s. Expected: fresh is true at 120 seconds and false at 121 seconds; no sleep-based timing.
4. **Out of order:** Given: A newer location is already stored. When: Submit an older update, then restart. Expected: Acknowledge as ignored without replacing the newer coordinates; retained location survives restart.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
