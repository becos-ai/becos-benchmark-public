# Privacy-safe responses and diagnostics

Redact sensitive account/provider data from public responses, audit views and errors. Owners can see their contact details, support sees masked contacts, finance sees monetary records without PIN/token/provider secrets.

## Public interfaces

- `account/audit/payment response views`
- `error and diagnostic envelopes`

## Acceptance criteria

1. **Role redaction:** Given: Owner, support and finance inspect the same permitted account/payment context. When: Read their authorized views. Expected: Return role-appropriate fields; support contacts are masked and finance sees no unrelated personal details.
2. **Credential leak:** Given: A request contains a synthetic PIN/token or fake provider secret and triggers an error. When: Inspect response and documented diagnostic output. Expected: Never include credential values, hashes, raw authorization headers or secret-bearing provider payloads.
3. **Cross entity:** Given: A user guesses another account/trip/payment ID. When: Read nested and collection endpoints. Expected: Enforce ownership before serialization; redaction alone is not authorization and collections cannot leak other users' rows.
4. **Audit retention:** Given: Existing audit entries contain sensitive synthetic contact fields. When: Read them through each role after restart. Expected: Apply redaction consistently to historical and new records without deleting legitimate financial/audit facts.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
