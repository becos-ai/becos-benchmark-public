# Pre-pickup booking amendments

Allow riders to amend route, stops, category or passenger count before pickup using a new quote and optimistic version. Keep an assignment only if its driver remains eligible; otherwise release it for redispatch. For an authorized trip, successfully replace the authorization for the new fare before committing the amendment; never capture above authorization. On decline preserve the original booking/authorization. On unknown provider outcome keep the amendment pending, preserve the old committed booking, and reconcile the same operation ID before settlement or another amendment. Concurrent stale amendments must not strand a replacement authorization; void unused replacements idempotently.

## Public interfaces

- `PATCH /trips/{id} with expected_version and quote_id`

## Acceptance criteria

1. **Amend route:** Given: A rider owns a requested/assigned trip and a valid new quote. When: Amend with the current version. Expected: Replace route and accepted price atomically, increment version and retain an eligible existing driver.
2. **Bad amendment:** Given: Trip started, caller unrelated, or replacement quote invalid. When: Request amendment. Expected: Reject with 409, 403 or the documented quote error; leave original booking, fare and quote usage intact.
3. **Stale version:** Given: Two amendments share the same expected_version, with an existing payment authorization. When: Submit both, including a replacement-authorization decline or unknown outcome. Expected: At most one commits; stale requests return 409 without overwriting the newer change. A decline preserves the original booking; unknown outcomes remain pending until reconciled under the same operation ID; void unused replacement authorizations without duplicate financial effects.
4. **Eligibility loss:** Given: Amendment requires a category/capacity the assigned driver lacks. When: Commit amendment then redispatch after restart. Expected: Release the old driver and invalidate its offer; retain one coherent amended trip and new accepted price.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
