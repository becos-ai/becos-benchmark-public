Next feature for the mobility backend in this repository: **Durable storage and schema migrations** (part 1 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

Introduce durable SQLite storage with ordered versioned migrations, safe repeated startup and explicit migration diagnostics. Preserve data across service restarts.

Interfaces: `CLI migrate`, `GET /health/ready`, `MOBILITY_MIGRATIONS_DIR`

Done when:
- **New database:** Given: An empty database path. When: Run migrate twice and start the service. Expected: Both migration commands succeed; readiness reports the current schema_version and database=ready.
- **Bad order:** Given: A migration fixture has duplicate version numbers. When: Run migrate. Expected: Reject duplicate versions before applying any newly discovered migration.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
