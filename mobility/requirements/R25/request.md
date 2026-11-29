# Auditable action history

Provide an immutable audit history of successful state-changing business actions, including actor, entity, action and timestamp. Failed authorization is a separate security diagnostic, never a fabricated successful action.

## Public interfaces

- `GET /trips/{id}/audit`
- `GET /payments/{id}/audit`

## Acceptance criteria

1. **Audit history:** Given: A trip is booked, assigned, completed and partially refunded. When: Read authorized history. Expected: Include committed actions with actor/entity and UTC time in timestamp/sequence order; financial actions reference stable operation IDs.
2. **Audit access:** Given: An unrelated rider attempts to read history or modify audit entries. When: Call the endpoints. Expected: Return 403 for reading; audit modification is unsupported and cannot alter past entries.
3. **Same time actions:** Given: Several actions share the fixed clock instant. When: Read history before and after restart. Expected: Stable sequence tie-breaking preserves action order and no duplicate audit action appears on idempotent replay.
4. **Audit transaction:** Given: A business operation rolls back after tentative audit creation. When: Read history. Expected: No successful audit action is committed for the rolled-back operation; deny diagnostics remain separate and sanitized.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
