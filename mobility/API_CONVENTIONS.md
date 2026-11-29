# Public API conventions — specification stage

`api-contract.json` supplies authored HTTP/CLI payload and response JSON Schemas;
`adapter-contract.json` defines configuration, signatures and fault/provider controls.
They are contracts, not implemented endpoints or evidence of application passes.
These conventions constrain observable behaviour, not internal class/table names.
Publish only conventions active through the current requirement to a solver.
Executable examples/adapters must be finished and gold-validated before freeze.

* Service launch contract: `python -m mobility serve --host HOST --port PORT`;
  JSON HTTP API, clean shutdown, database selected by `MOBILITY_DATABASE_PATH`.
* Configuration: documented JSON file plus environment overrides; invalid configuration
  exits nonzero before listening. `MOBILITY_NOW` fixes the test clock. Changing it by
  restarting the service must retain database state. No testing backdoor in public HTTP.
* Application identity uses opaque IDs; tests obtain IDs from responses and never
  assume UUIDs, table IDs or filesystem paths. JSON responses use snake_case names.
* Errors: JSON `{error:{code,message}}`, no traceback/credentials/internal SQL.
  HTTP 400 malformed input, 401 unauthenticated, 403 unauthorized, 404 absent,
  409 conflicting state/idempotency, 422 invalid domain values, 429 rate limit,
  503 temporary provider/service unavailability. Require stable error codes.
* From R06 onward authenticate with bearer tokens obtained from the documented
  credential endpoint. Preserve public onboarding/health. Earlier account tests must
  acquire appropriate credentials once R06 activates; this changes the test fixture,
  not the account contract. Tokens/provider signatures in fixtures are synthetic.
  Bootstrap operators exist at this point; support/finance/operations scopes become
  enforced at R36. Omitted scopes then grant none. Token lifetime is 3600 seconds.
* Mutating HTTP tests make assertions on persisted effects as well as status codes.
  Retryable APIs state idempotency-key scope, payload mismatch and retention explicitly.
* Money: integer USD cents; nonnegative amounts unless a ledger entry explicitly
  represents a signed adjustment. Decimal ROUND_HALF_UP, no binary-float arithmetic
  for financial totals. Tests check business invariants, not private ledger layout.
* Geography: latitude [-90,90], longitude [-180,180], distance via haversine on a
  sphere of radius 6,371,008.8 m. Use unrounded distance for boundary checks; quote
  distance_m rounds half up to integer metres. Deterministic tests avoid borderline
  float ambiguity unless testing a documented inclusive boundary.
* Timestamps: aware ISO-8601, UTC-normalized comparisons, explicit expiry boundary:
  expiry at T is invalid when now >= T. Scheduling accepts explicit offsets only.
* Collections expose documented stable ordering. R39 introduces cursor pagination
  for reports, not an unannounced breaking change to every existing endpoint.
  Report time ranges are from-inclusive/to-exclusive; omitted bounds are unbounded.
  Cursor snapshots live 900 seconds from initial creation, survive restart and are not
  renewed by pagination. Page size defaults to 50, maximum 100. Invalid/expired cursors
  return 422 with cursor_invalid/cursor_expired codes. Scope/filters bind the cursor.
* Fake provider scenario tables define success, failure, delay and callback outcomes;
  no calls to external services. Injection is via private test configuration/fake
  adapters, not privileged production HTTP endpoints. Freeze those adapter interfaces
  and exact environment fields before converting tests to executable form.

All CLI commands allow common --config; snake_case argument names map to --kebab-case,
booleans to flags, structured values to JSON. Decode/precedence rules are in the adapter
contract. Financial keys are body operation_key; trip creation accepts optional
Idempotency-Key from R16. Replays return the original success status/body. Pending
provider results return 503 with a stable code; GET exposes pending state. Never
silently convert an unknown result to a decline.

`DECISIONS.md` specifies cumulative refunds, entitlement adjustments, authorization-safe
amendments, debt and operating eligibility. These rules also appear in the affected
public requests. Project only active fields/endpoints/failure points through the current
phase; the full private contract contains future features and must not reach solvers.
Review these contracts before implementation; hidden tests must not invent choices.
