# Operational reports and cursor pagination

Expose scoped operational reports filtered by UTC time range and status. Use stable cursor pagination over a fixed report snapshot so new writes do not duplicate/skip rows or change that report's totals. Default page size is 50, maximum 100; cursor lifetime is fifteen minutes from initial snapshot creation and cannot be extended by pagination. Invalid/expired cursors return 422 with distinct codes. Preserve valid cursor snapshots through restart.

## Public interfaces

- `GET /admin/reports/trips`
- `GET /admin/reports/settlements`

## Acceptance criteria

1. **Filtered report:** Given: Trips and settlements span several times/statuses. When: Request an authorized report with filters. Expected: Return matching rows and totals only, with stable timestamp/ID order and appropriate privacy fields.
2. **Invalid report:** Given: Range is reversed, page size invalid or cursor malformed/used with different filters. When: Request a page. Expected: Return 422; reject wrong-scope access with 403 instead of leaking counts.
3. **Pagination writes:** Given: A report's first page is issued, then new matching rows are added. When: Follow its remaining cursors. Expected: Enumerate exactly the fixed snapshot once; a new first-page request may include new rows.
4. **Report restart:** Given: Restart between report pages and advance the clock to fifteen minutes after snapshot creation. When: Resume before expiry, then at expiry. Expected: Before expiry preserve the same snapshot; at expiry return 422 code=cursor_expired. Pagination must not renew its lifetime or silently switch snapshots.

## Development conditions

Use the existing repository and its active documented conventions. Do not call live
external services or use large fixtures. Preserve still-applicable earlier behaviour.
You may add tests and project documentation. Do not alter provided acceptance tests.
Work in this session only; do not delegate to another AI agent.
