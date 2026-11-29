# Scoped operator administration

Introduce configured operator principals with separate support, finance and operations scopes. Permit audited commands rather than arbitrary database updates; existing protected financial/dispatch commands become explicitly scoped.

## Public interfaces

- `operator authentication configuration`
- `operator command routes`
- `audit views`

## Acceptance criteria

1. **Scoped command:** Given: A finance operator and a legitimate payout/refund command. When: Execute the command. Expected: Allow the action only within finance scope and append actor/action/reason to audit history.
2. **Scope denial:** Given: Support or a rider attempts payout; finance attempts dispatch override. When: Invoke commands outside scope. Expected: Return 403 with no business-state mutation; reject unknown scope names during configuration.
3. **Bounded override:** Given: An operations operator overrides a requested trip's assignment with a reason. When: Perform and replay the command. Expected: Revalidate eligibility/state, preserve one assignment and audit the override; terminal trips cannot be reopened.
4. **Admin safety:** Given: An operator attempts raw state/table mutation through the API. When: Submit unsupported administrative input. Expected: Reject it; do not expose a generic SQL/state-setting endpoint or bypass financial idempotency.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
