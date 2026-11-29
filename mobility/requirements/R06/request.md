# Authentication and role boundaries

Issue one-hour bearer tokens for rider/driver credentials and a configured bootstrap operator. Protect private account operations; keep onboarding and health public. The operator may run explicit financial/operational commands, never raw state updates. A user cannot operate another account or role. Later scoped operator roles refine this bootstrap authority without requiring an unimplemented identity mechanism.

## Public interfaces

- `POST /auth/token`
- `GET /auth/me`
- `Authorization: Bearer TOKEN`
- `existing rider/driver profile routes`

## Acceptance criteria

1. **Owner login:** Given: A registered rider with matching PIN and a configured bootstrap operator. When: Obtain each token and inspect its principal; read/update the rider as owner. Expected: Return one-hour tokens and the correct principal roles; owner actions succeed and responses never reveal credential material. Bootstrap operator authentication exists before privileged financial commands are introduced.
2. **Invalid login:** Given: Unknown account or wrong PIN. When: Request a token. Expected: Return the same 401 error shape for both; malformed credentials return 422 without issuing a token.
3. **Token expiry:** Given: A token expires at a known instant. When: Advance the injected clock exactly to expiry and request a private profile. Expected: Return 401 at and after expiry; the same token works strictly before expiry.
4. **Cross account:** Given: Two riders and a driver have valid tokens. When: Use one token to mutate the other's profile or a different role's account. Expected: Return 403 with no change; missing/invalid bearer token returns 401. Public onboarding and health remain accessible.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
