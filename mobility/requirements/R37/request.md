# Account suspension and reinstatement

Allow support operators to suspend/reinstate riders and drivers with an audited reason. Suspended riders cannot create new bookings. Suspending a driver revokes pending offers and releases pre-pickup assignments for redispatch without charging the rider; it blocks new offers but permits an already in-progress trip to finish safely. Reinstatement never revives revoked offers. Preserve all existing financial obligations, source IDs and idempotency records.

## Public interfaces

- `POST /admin/accounts/{kind}/{id}/suspend`
- `POST /admin/accounts/{kind}/{id}/reinstate`

## Acceptance criteria

1. **Suspension:** Given: A support operator suspends an account. When: Attempt a new booking or dispatch to that account. Expected: Reject new rider bookings and exclude suspended drivers; store reason and operator in audit.
2. **Unauthorized suspension:** Given: A rider/driver or wrong-scope operator submits suspension. When: Invoke the endpoint. Expected: Return 403; no account status or active trip is changed.
3. **Active obligations:** Given: A driver is suspended during an in_progress trip with pending payment. When: Complete the trip and settle/refund it. Expected: Permit safe completion and legitimate financial settlement; do not make suspension erase debt or refundability.
4. **Reinstate restart:** Given: A driver is suspended while offered or assigned-before-pickup, then reinstated after restart. When: Inspect the old offer/assignment and redispatch. Expected: Revoke the offer, release a pre-pickup assignment without a rider fee and return the trip to requested. Do not revive old work on reinstatement; permit only fresh eligibility checks and make repeated suspension/reinstatement idempotent.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
