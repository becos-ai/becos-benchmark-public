# Configuration and deterministic clock

Support validated JSON configuration with environment overrides and an injectable clock. Document precedence so local tests never need sleeps.

## Public interfaces

- `CLI serve --config FILE`
- `MOBILITY_NOW`
- `MOBILITY_DATABASE_PATH`

## Acceptance criteria

1. **Precedence:** Given: File sets host/port, clock and database path; environment overrides port and database path. When: Launch with both sources. Expected: Environment overrides matching file fields; unspecified file settings remain effective. Check port and clock immediately; verify effective database-path precedence using a migration sentinel when durable storage becomes available.
2. **Invalid config:** Given: A malformed JSON file or invalid port. When: Start with that configuration. Expected: Exit nonzero before listening; identify the invalid field without exposing credentials.
3. **Clock offset:** Given: MOBILITY_NOW is an aware timestamp with a non-UTC offset. When: Read the documented service time in readiness output. Expected: Return the equivalent UTC instant; keep it fixed across requests until restart.
4. **Invalid clock:** Given: A naive or unparseable MOBILITY_NOW value. When: Launch the service. Expected: Reject it before listening; do not silently fall back to wall-clock time.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
