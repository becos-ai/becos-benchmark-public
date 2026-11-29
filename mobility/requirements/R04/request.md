# Rider account management

Allow rider registration, lookup and profile updates. Names are nonempty; contact emails are unique case-insensitively. Store credentials safely and never return a PIN or its hash.

## Public interfaces

- `POST /riders`
- `GET /riders/{id}`
- `PATCH /riders/{id}`

## Acceptance criteria

1. **Register update:** Given: A valid name, email and synthetic PIN. When: Register and change the name. Expected: Create one opaque rider ID; lookup returns the updated public profile without credential material.
2. **Invalid input:** Given: An empty name, malformed email or PIN shorter than six characters. When: Attempt registration. Expected: Return 422 with no account created; duplicate normalized email returns 409.
3. **Missing profile:** Given: An unknown opaque rider ID. When: Read or update the profile. Expected: Return 404; do not create a placeholder account.
4. **Durability:** Given: A registered rider. When: Restart then update the rider to another rider's email. Expected: The original account survives; conflicting update returns 409 and leaves both profiles unchanged.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
