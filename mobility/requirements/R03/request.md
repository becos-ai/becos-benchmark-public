# Durable storage and schema migrations

Introduce durable SQLite storage with ordered versioned migrations, safe repeated startup and explicit migration diagnostics. Preserve data across service restarts.

## Public interfaces

- `CLI migrate`
- `GET /health/ready`
- `MOBILITY_MIGRATIONS_DIR`

## Acceptance criteria

1. **New database:** Given: An empty database path. When: Run migrate twice and start the service. Expected: Both migration commands succeed; readiness reports the current schema_version and database=ready.
2. **Bad order:** Given: A migration fixture has duplicate version numbers. When: Run migrate. Expected: Reject duplicate versions before applying any newly discovered migration.
3. **Restart:** Given: The test adapter inserts a synthetic sentinel using a documented migration fixture. When: Restart and migrate again. Expected: The sentinel persists once; applied migrations are not repeated.
4. **Rollback:** Given: A migration contains valid SQL followed by failing SQL. When: Run migrate against a prior valid database. Expected: Roll back that entire migration and its version marker; preserve prior schema/data; exit nonzero.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
