# Recover outstanding work after restart

Recover expired offers, pending provider operations and undelivered events after restart. Recovery uses the injected clock and may run repeatedly without rerunning completed business effects.

## Public interfaces

- `CLI recover`
- `operator recovery diagnostics`

## Acceptance criteria

1. **Recover pending:** Given: The service stops with an unexpired offer and pending outbox/payment work. When: Restart and invoke recover. Expected: Retain live assignments; resume only outstanding work with original operation/event IDs.
2. **Recovery input:** Given: An invalid recovery option or unreadable database. When: Invoke recover. Expected: Exit nonzero with sanitized diagnostics; do not declare success or create a new empty database over existing state.
3. **Expired offer:** Given: Clock advances beyond an outstanding offer while stopped. When: Recover twice. Expected: Expire and release the reservation once; the driver is available, and redispatch respects prior expiry exclusions.
4. **Partial recovery:** Given: One provider operation fails while independent recovery work is valid. When: Run recovery then retry after fixing the adapter. Expected: Complete independent safe work, retain explicit pending failure state and converge without duplicate captures/events.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
