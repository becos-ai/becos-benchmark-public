# Financial reconciliation

Reconcile internal capture/refund/payout records against a deterministic fake-provider statement signed using HMAC-SHA256 over its exact bytes. Report missing/duplicate/mismatched events, apply only unambiguous missing records idempotently and require operator review for conflicting amounts.

## Public interfaces

- `CLI finance reconcile --statement FILE --dry-run`
- `scoped reconciliation report`

## Acceptance criteria

1. **Reconcile missing:** Given: A signed fixture statement includes a known operation missing its local acknowledgment. When: Dry-run then apply reconciliation. Expected: Dry-run changes nothing; apply records the unambiguous provider outcome once and produces an audited reconciliation report.
2. **Ambiguous statement:** Given: A provider statement conflicts on currency/amount or contains malformed operation IDs. When: Reconcile. Expected: Flag conflicting rows for review without inventing charges/refunds or silently balancing accounts; invalid input is rejected.
3. **Duplicate statement:** Given: The same statement/event is processed repeatedly. When: Reconcile before and after restart. Expected: Stable source IDs deduplicate effects; report totals equal actual captured/refunded/paid facts, including credit-funded portions correctly.
4. **Reconciliation crash:** Given: Failure occurs during applying an adjustment that affects payouts. When: Restart and repeat. Expected: Apply adjustment/audit/receipt atomically or safely retry; preserve completed payouts and append needed later corrections instead of rewriting history.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
