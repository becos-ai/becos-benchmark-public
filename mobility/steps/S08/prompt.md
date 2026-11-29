Next feature for the mobility backend in this repository: **Rider account management** (part 2 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

This continues the earlier part (register update, invalid input). Allow rider registration, lookup and profile updates. Names are nonempty; contact emails are unique case-insensitively. Store credentials safely and never return a PIN or its hash.

Interfaces: `POST /riders`, `GET /riders/{id}`, `PATCH /riders/{id}`

Done when:
- **Missing profile:** Given: An unknown opaque rider ID. When: Read or update the profile. Expected: Return 404; do not create a placeholder account.
- **Durability:** Given: A registered rider. When: Restart then update the rider to another rider's email. Expected: The original account survives; conflicting update returns 409 and leaves both profiles unchanged.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
