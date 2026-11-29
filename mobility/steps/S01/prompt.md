Next feature for the mobility backend in this repository: **Service lifecycle and health** (part 1 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

Create a locally runnable JSON backend with liveness/readiness endpoints, graceful shutdown and consistent errors. Do not add external services.

Interfaces: `CLI serve --host --port`, `GET /health/live`, `GET /health/ready`

Done when:
- **Startup:** Given: A clean process and unused port. When: Start the service and request both health endpoints. Expected: Both return HTTP 200 JSON with status=ok; liveness does not mutate state.
- **Unknown route:** Given: A running service. When: Request a nonexistent route. Expected: Return HTTP 404 and the shared JSON error envelope; never HTML or traceback.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
