Next feature for the mobility backend in this repository: **Drivers and vehicle registration** (part 2 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

This continues the earlier part (registration, invalid vehicle). Register drivers and their vehicles with unique license plates, category and capacity. Vehicle ownership is immutable. A driver may select one active vehicle.

Interfaces: `POST /drivers`, `POST /drivers/{id}/vehicles`, `PATCH /drivers/{id}/active-vehicle`, `GET /drivers/{id}`

Done when:
- **Ownership:** Given: Two drivers with separate vehicles. When: Select the other driver's vehicle. Expected: Reject the change with 409 before authentication exists, or 403 once it exists; preserve both selections.
- **Inactive selection:** Given: A driver has an inactive vehicle. When: Attempt to select it. Expected: Return 409 and keep the prior active selection; do not silently reactivate the vehicle.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
