Next feature for the mobility backend in this repository: **Configuration and deterministic clock** (part 1 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

Support validated JSON configuration with environment overrides and an injectable clock. Document precedence so local tests never need sleeps.

Interfaces: `CLI serve --config FILE`, `MOBILITY_NOW`, `MOBILITY_DATABASE_PATH`

Done when:
- **Precedence:** Given: File sets host/port, clock and database path; environment overrides port and database path. When: Launch with both sources. Expected: Environment overrides matching file fields; unspecified file settings remain effective. Check port and clock immediately; verify effective database-path precedence using a migration sentinel when durable storage becomes available.
- **Invalid config:** Given: A malformed JSON file or invalid port. When: Start with that configuration. Expected: Exit nonzero before listening; identify the invalid field without exposing credentials.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
