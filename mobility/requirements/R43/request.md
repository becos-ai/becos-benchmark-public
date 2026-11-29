# Driver shift and rest limits

Track driver working time from online intervals. Cap a shift at eight hours and require thirty consecutive offline minutes to reset it. Stop offering new trips at the limit, but allow an in-progress trip to finish.

## Public interfaces

- `driver availability and eligibility`
- `driver shift summary`
- `recovery`

## Acceptance criteria

1. **Shift accounting:** Given: A driver works several online intervals separated by short breaks. When: Read shift summary and search eligibility. Expected: Accumulate online time across breaks shorter than thirty minutes; exclude new offers once the cap is reached.
2. **Bad time:** Given: An availability update would move recorded time backward. When: Apply it under a regressed injected clock. Expected: Reject the inconsistent transition with 409; do not generate negative work time or extra allowance.
3. **Rest boundary:** Given: A capped driver is offline for 29m59s or 30m exactly. When: Request online/dispatch eligibility. Expected: Do not reset before thirty minutes; reset at thirty consecutive minutes, including across restart.
4. **Active shift limit:** Given: A driver reaches eight hours during an active trip. When: Finish it then redispatch. Expected: Permit safe completion but exclude the driver from new work until qualified rest; persist shift accounting through recovery.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
