Next feature for the mobility backend in this repository: **Durable storage and schema migrations** (part 2 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

This continues the earlier part (new database, bad order). Introduce durable SQLite storage with ordered versioned migrations, safe repeated startup and explicit migration diagnostics. Preserve data across service restarts.

Interfaces: `CLI migrate`, `GET /health/ready`, `MOBILITY_MIGRATIONS_DIR`

Done when:
- **Restart:** Given: The test adapter inserts a synthetic sentinel using a documented migration fixture. When: Restart and migrate again. Expected: The sentinel persists once; applied migrations are not repeated.
- **Rollback:** Given: A migration contains valid SQL followed by failing SQL. When: Run migrate against a prior valid database. Expected: Roll back that entire migration and its version marker; preserve prior schema/data; exit nonzero.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
