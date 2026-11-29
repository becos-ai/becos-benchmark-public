# Atomic versioned policy reload

Reload pricing, dispatch and operational policies as immutable versions without restarting. Validate the whole candidate before activation. Existing quotes/bookings retain their accepted financial policy; new decisions use the active version.

## Public interfaces

- `POST /admin/policies/validate`
- `POST /admin/policies/activate`
- `GET /admin/policies/active`

## Acceptance criteria

1. **Activate policy:** Given: An authorized operations operator submits a complete valid policy version. When: Validate and activate it. Expected: New quotes/dispatch use the active version; diagnostics expose its immutable version ID and activation instant.
2. **Invalid candidate:** Given: One candidate field violates any configured pricing/dispatch/limit constraint. When: Attempt activation. Expected: Return 422 and keep every old active field; no partially applied policy becomes observable.
3. **In flight policy:** Given: A booking/quote predates activation and another request follows it. When: Settle the old booking and create a new quote. Expected: Preserve old financial commitments; new requests use the new version; an explicit amendment requires a newly accepted quote.
4. **Reload race restart:** Given: Two activations race or activation is interrupted during commit. When: Restart and inspect policy/read results. Expected: Exactly one coherent version is active; immutable versions remain auditable and invalid/stale activation cannot overwrite a newer committed version.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
