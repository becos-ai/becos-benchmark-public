Next feature for the mobility backend in this repository: **Drivers and vehicle registration** (part 1 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

Register drivers and their vehicles with unique license plates, category and capacity. Vehicle ownership is immutable. A driver may select one active vehicle.

Interfaces: `POST /drivers`, `POST /drivers/{id}/vehicles`, `PATCH /drivers/{id}/active-vehicle`, `GET /drivers/{id}`

Done when:
- **Registration:** Given: A driver with valid credentials and a basic four-seat vehicle. When: Register and select that vehicle. Expected: Driver lookup returns its active vehicle and no credentials; both records persist after restart.
- **Invalid vehicle:** Given: Capacity is zero, negative or noninteger, or category is unknown. When: Register a vehicle. Expected: Return 422; reject a duplicate normalized plate with 409 without changing the original vehicle.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
