Next feature for the mobility backend in this repository: **Configuration and deterministic clock** (part 2 of 2).
Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.

This continues the earlier part (precedence, invalid config). Support validated JSON configuration with environment overrides and an injectable clock. Document precedence so local tests never need sleeps.

Interfaces: `CLI serve --config FILE`, `MOBILITY_NOW`, `MOBILITY_DATABASE_PATH`

Done when:
- **Clock offset:** Given: MOBILITY_NOW is an aware timestamp with a non-UTC offset. When: Read the documented service time in readiness output. Expected: Return the equivalent UTC instant; keep it fixed across requests until restart.
- **Invalid clock:** Given: A naive or unparseable MOBILITY_NOW value. When: Launch the service. Expected: Reject it before listening; do not silently fall back to wall-clock time.

The exact API and adapter contracts and examples for this feature are in `.pilot-task/` (`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.
Use the existing repository and its active documented conventions. Do not call live external services or use large fixtures. Preserve still-applicable earlier behaviour. You may add tests and project documentation. Do not alter provided acceptance tests. Work in this session only; do not delegate to another AI agent.
