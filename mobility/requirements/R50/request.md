# Service zones and cross-zone restrictions

Introduce named rectangular service zones with policy versions and eligible vehicle categories. Pickups must be in an active zone; cross-zone dropoff is allowed only by the pickup zone's policy. Enforce consistently in quotes, amendments, immediate and scheduled dispatch. Apply current operating restrictions before dispatch/start, but never reprice accepted financial commitments. If a new restriction prevents an unstarted accepted ride, terminate it as service_unavailable, charge zero, release resources/authorizations/credit reservations and refund any captured funds idempotently. An in-progress trip may finish safely under its accepted route. Do not silently assign an unsafe vehicle or retroactively change a completed trip.

## Public interfaces

- `versioned zone policy`
- `quote/booking zone fields`
- `existing eligibility and scheduled workflows`

## Acceptance criteria

1. **Zone trip:** Given: Pickup lies in an active zone that allows the requested category and destination. When: Quote/book/dispatch immediately and on schedule. Expected: Persist pickup-zone policy with the accepted financial quote and apply the same eligibility restrictions in both flows.
2. **Zone denial:** Given: Pickup is outside active zones, category disallowed or cross-zone dropoff forbidden. When: Quote or amend. Expected: Return 422 with a specific domain code; failed amendment preserves the previous valid booking/assignment.
3. **Zone boundary:** Given: Pickup lies on two inclusive rectangular boundaries. When: Resolve its zone by lower numeric priority then zone-ID order. Expected: Choose deterministically; reject overlapping interiors with equal priorities. Shared edges may tie and use zone ID; differing priorities may disambiguate overlapping interiors.
4. **Zone policy change:** Given: A zone is deactivated after an ordinary or scheduled booking was accepted, before it starts. When: Activate policy then dispatch/start old work and request new work. Expected: Reject unsafe new work; terminate blocked unstarted bookings as service_unavailable with zero rider charge and idempotent release/refund. Preserve accepted fare records; permit already in-progress trips to finish without repricing.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
