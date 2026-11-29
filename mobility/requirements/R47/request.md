# Consistent backup and restore

Create local backups with a manifest/checksum and restore them into a separate offline database path. Preserve consistent active trips, financial records and recovery state. Never overwrite a running service database implicitly.

## Public interfaces

- `CLI backup --output DIR`
- `CLI restore --input DIR --database PATH`

## Acceptance criteria

1. **Backup restore:** Given: A database contains accounts, active trips, payments and pending events. When: Back up and restore to an unused path. Expected: Restored service exposes consistent business state and can safely run recovery without duplicate financial effects.
2. **Unsafe target:** Given: Restore target is nonempty or used by a running service. When: Attempt restore without explicit offline replacement authorization. Expected: Reject before modifying target; path/manifest errors produce sanitized nonzero exit.
3. **Snapshot consistency:** Given: A write transaction overlaps backup creation. When: Restore the completed backup. Expected: Observe one consistent committed point, not mixed pre/post state; preserve referential and accounting invariants.
4. **Corrupt backup:** Given: Backup content or checksum is altered, or restore is interrupted. When: Attempt restore then inspect destination. Expected: Detect corruption before activation; preserve existing data and never present a partial restored database as ready.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
