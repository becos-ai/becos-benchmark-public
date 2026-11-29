# Service lifecycle and health

Create a locally runnable JSON backend with liveness/readiness endpoints, graceful shutdown and consistent errors. Do not add external services.

## Public interfaces

- `CLI serve --host --port`
- `GET /health/live`
- `GET /health/ready`

## Acceptance criteria

1. **Startup:** Given: A clean process and unused port. When: Start the service and request both health endpoints. Expected: Both return HTTP 200 JSON with status=ok; liveness does not mutate state.
2. **Unknown route:** Given: A running service. When: Request a nonexistent route. Expected: Return HTTP 404 and the shared JSON error envelope; never HTML or traceback.
3. **Shutdown:** Given: A running service. When: Send SIGTERM, then start again on the same port. Expected: Exit cleanly within five seconds; the next process can bind the port.
4. **Bind failure:** Given: Another process owns the configured port. When: Start the service on that port. Expected: Exit nonzero without claiming readiness or terminating the unrelated process.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
