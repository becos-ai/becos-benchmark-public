# Retention and account anonymization

Support audited account-deletion requests and retention cleanup. Remove/anonymize personal profile/location data while retaining necessary trip/payment/payout facts for a configured accounting-retention period, default 365 days from the latest terminal settlement/refund adjustment. Never expire facts supporting unsettled balances, pending refunds or carried payout debt. Block deletion with an active trip. Retained pseudonymous identifiers must preserve financial and audit links without exposing personal data.

## Public interfaces

- `POST /accounts/me/deletion-request`
- `CLI retention clean`

## Acceptance criteria

1. **Anonymize:** Given: An owner has completed trips and settled payments but no active trip. When: Request deletion and run cleanup. Expected: Remove personal identifiers/precise locations from exposed views; retain consistent pseudonymous financial facts.
2. **Active account:** Given: An account has an assigned/in_progress trip or caller is unrelated. When: Request deletion. Expected: Return 409 for active work or 403 for unrelated actor; do not strand current trips or erase credentials prematurely.
3. **Retention boundary:** Given: Accounting records reach configured retention expiry. When: Clean at and before the boundary. Expected: Retain legally configured records before expiry; expire only permitted records at/after it without breaking aggregate invariants.
4. **Repeat cleanup:** Given: Cleanup is interrupted and repeated after restart. When: Resume cleanup. Expected: Idempotently finish without double-deleting financial obligations, corrupting reports or retaining exposed personal identifiers.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
