Next feature for the mobility backend in this repository: **Rider account management** (part 1 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

Allow rider registration, lookup and profile updates. Names are nonempty; contact emails are unique case-insensitively. Store credentials safely and never return a PIN or its hash.

Interfaces: `POST /riders`, `GET /riders/{id}`, `PATCH /riders/{id}`

Done when:
- **Register update:** Given: A valid name, email and synthetic PIN. When: Register and change the name. Expected: Create one opaque rider ID; lookup returns the updated public profile without credential material.
- **Invalid input:** Given: An empty name, malformed email or PIN shorter than six characters. When: Attempt registration. Expected: Return 422 with no account created; duplicate normalized email returns 409.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
