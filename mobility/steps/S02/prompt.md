Next feature for the mobility backend in this repository: **Service lifecycle and health** (part 2 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

This continues the earlier part (startup, unknown route). Create a locally runnable JSON backend with liveness/readiness endpoints, graceful shutdown and consistent errors. Do not add external services.

Interfaces: `CLI serve --host --port`, `GET /health/live`, `GET /health/ready`

Done when:
- **Shutdown:** Given: A running service. When: Send SIGTERM, then start again on the same port. Expected: Exit cleanly within five seconds; the next process can bind the port.
- **Bind failure:** Given: Another process owns the configured port. When: Start the service on that port. Expected: Exit nonzero without claiming readiness or terminating the unrelated process.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
