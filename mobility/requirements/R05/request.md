# Drivers and vehicle registration

Register drivers and their vehicles with unique license plates, category and capacity. Vehicle ownership is immutable. A driver may select one active vehicle.

## Public interfaces

- `POST /drivers`
- `POST /drivers/{id}/vehicles`
- `PATCH /drivers/{id}/active-vehicle`
- `GET /drivers/{id}`

## Acceptance criteria

1. **Registration:** Given: A driver with valid credentials and a basic four-seat vehicle. When: Register and select that vehicle. Expected: Driver lookup returns its active vehicle and no credentials; both records persist after restart.
2. **Invalid vehicle:** Given: Capacity is zero, negative or noninteger, or category is unknown. When: Register a vehicle. Expected: Return 422; reject a duplicate normalized plate with 409 without changing the original vehicle.
3. **Ownership:** Given: Two drivers with separate vehicles. When: Select the other driver's vehicle. Expected: Reject the change with 409 before authentication exists, or 403 once it exists; preserve both selections.
4. **Inactive selection:** Given: A driver has an inactive vehicle. When: Attempt to select it. Expected: Return 409 and keep the prior active selection; do not silently reactivate the vehicle.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
