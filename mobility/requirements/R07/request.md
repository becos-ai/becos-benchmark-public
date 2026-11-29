# Driver availability

Let a driver switch online/offline using an eligible active vehicle. Preserve explicit availability through restart; a busy driver must not be made dispatchable by toggling availability.

## Public interfaces

- `PATCH /drivers/{id}/availability`
- `GET /drivers/{id}`

## Acceptance criteria

1. **Availability:** Given: An authenticated driver has an eligible active vehicle. When: Switch online then offline. Expected: Both transitions succeed and lookup reports the last requested availability.
2. **No vehicle:** Given: A driver has no eligible active vehicle. When: Request online status. Expected: Return 409 and remain offline; unknown availability values return 422.
3. **Owner only:** Given: Another driver's token. When: Change this driver's availability. Expected: Return 403 without changing its status.
4. **Restart:** Given: An online driver. When: Restart the service. Expected: Persist requested availability. Once trip assignment exists, online status alone must not make an assigned driver eligible.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
