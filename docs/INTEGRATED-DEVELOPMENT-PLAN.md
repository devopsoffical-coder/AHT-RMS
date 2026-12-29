# AHT RMS — Integrated Development Plan

## Purpose
Complete the remaining AHT RMS work on an integration branch, preserve all existing work, implement the full scope before the final stage-by-stage validation campaign, and merge to `main` only after required checks pass.

## Safety and integration rules
- Base this work on the current `main`; do not rewrite or force-push existing branches.
- Preserve all existing feature, fix, safety, and local-update branches. Integrate their changes selectively after reviewing their diffs and dependencies.
- Treat PR #41 as an open draft validation track, not as proof that the work is complete. Do not merge it until its required checks pass.
- PR #31 is already merged; do not reimplement its open-return editing work without first checking current `main`.
- Keep database migrations additive and backward-safe. Never modify production/local data during code integration.
- Use atomic database transactions, row locks where needed, idempotency keys for retried financial/stock operations, and audit records for every posted correction.
- Do not claim a feature or test is complete unless the implementation and its relevant automated checks have actually succeeded.

## Workstream 0 — Baseline and inventory
1. Record the current `main` commit and create this integration branch from it.
2. Inventory open PRs, all feature/fix branches, migrations, CI workflows, and existing tests.
3. Compare each candidate branch with `main`; classify changes as already merged, independent, overlapping, or conflicting.
4. Integrate only reviewed changes, preserving the local safety branch and never force-pushing.
5. Build a dependency map for return corrections, stock movements, party ledgers, settlements, invoices, reports, and backup/restore.

## Workstream 1 — Shared posted-operation correction engine
1. Define a single service boundary for posted return amendments.
2. Validate permissions, source ownership, status, quantity limits, dates, prices, piece codes, supplier/source links, and settlement constraints before writes.
3. Calculate before/after deltas for pieces, stock, customer/supplier balances, cash/bank accounts, and consumption.
4. Apply the delta atomically with deterministic lock ordering and idempotency protection.
5. Write an immutable audit record containing actor, reason, old values, new values, and linked compensating movements.
6. Ensure any failure rolls back every stock and financial side effect.

## Workstream 2 — Complete posted customer and supplier return editing
1. Add pieces after posting.
2. Remove pieces after posting, with explicit source/ownership validation.
3. Edit quantity, unit price, piece code, inspection status, rejection reason, supplier assignment, and production date where valid.
4. Recalculate consumption when its basis or production date changes; create a traceable financial adjustment for the delta.
5. Keep supplier-return stock restricted to eligible customer-returned source pieces.
6. Prevent changes that would invalidate a linked supplier return or an already settled operation unless a safe compensating workflow exists.
7. Keep retries idempotent and expose clear API errors to the UI.

## Workstream 3 — Barter and mixed cash/goods settlement
1. Support customer sales settled by goods plus cash.
2. Support supplier purchases settled by goods plus cash.
3. Support paying supplier balances with eligible goods and cash.
4. Support customer top-up using goods and cash.
5. Validate goods ownership, valuation, quantity, cost basis, warehouse, and cash/bank account.
6. Link all invoice, stock, ledger, and cash movements to one auditable transaction.

## Workstream 4 — Item, company, price, and search consistency
1. Review item type/model/category and item-company relationships.
2. Verify default sale/cost prices are suggestions only and preserve explicit invoice prices.
3. Preserve historical transaction prices when master prices change.
4. Standardize search, filtering, pagination, and empty states across all screens.
5. Verify company/supplier assignment and permissions.

## Workstream 5 — Reports and reconciliation
1. Complete accepted/rejected quantities and rejection-reason reports.
2. Complete consumption, customer/supplier return, barter, stock, and settlement reports.
3. Reconcile report totals against source movements and ledger entries.
4. Verify date basis, local date boundaries, filters, exports, and role permissions.

## Workstream 6 — Backup and restore hardening
1. Validate backup contents and PostgreSQL dump readability before accepting a backup.
2. Include database and media attachments with hashes and a manifest.
3. Serialize backup and restore operations with one lock.
4. Keep services stopped throughout destructive restore steps.
5. On failure, preserve the original error and restore service availability without deleting the safety backup.
6. Verify restored database connectivity, schema, media integrity, and application health.

## Workstream 7 — UI/API integration
1. Connect the completed workflows to the UI only after API contracts stabilize.
2. Provide add/remove/edit piece flows for posted returns with clear confirmation and validation errors.
3. Show consumption basis and financial deltas explicitly.
4. Ensure role-based access, loading/error states, and prevention of duplicate submissions.
5. Build the frontend and verify all referenced API fields and routes.

## Validation campaign — after implementation workstreams are complete
Run and record these stages in order:
1. Migration consistency and clean PostgreSQL-backed Django test suite.
2. Targeted tests for posted return add/remove/edit, idempotency, rollback, and audit.
3. Stock and customer/supplier ledger invariants.
4. Consumption and historical financial adjustment tests.
5. Sales/purchases and mixed goods/cash barter tests.
6. Reports and reconciliation tests.
7. Backup/restore PowerShell parsing, Docker Compose validation, and a real disposable-environment restore test.
8. Frontend TypeScript/Vite build and UI smoke tests.
9. Offline bundle/package checks and full end-to-end workflow.
10. Re-run all affected checks after fixes; attach actual CI results.

## Release gate
- No unresolved merge conflicts.
- All required backend, frontend, migration, PowerShell, Docker, and offline-package checks pass.
- No known stock or ledger invariant violations.
- Backup and restore have passed in a disposable test environment.
- Reviewed changes are merged to `main` only after the gate passes.
- Local deployment instructions must preserve the database and media and require a fresh local backup first.

## Current baseline facts recorded during planning
- PR #41 is open and marked draft; its own description says it is not release-ready and lists PostgreSQL Django tests, frontend build, PowerShell parsing, Docker Compose validation, and offline bundle checks as required.
- PR #31 is merged and covers open return-order editing and validation; verify current `main` before changing that area.
- Recent `main` history includes merged PR #39 for incremental return inspection and preserving drafts.
- Existing branches include posted-return correction, piece-consumption date, accounting/sales/purchases, detailed return reports, and backup/restore fixes; inspect and compare before integrating.


## Initial code review findings (2026-12-27)
- `main` currently points to `8890d1e03855fad5763cabd7d32d8f7b55f2c5d4`.
- `fix/posted-return-correction-20261226` is 247 commits ahead of `main` with 0 commits behind, and changes 24 files. It contains a substantial `return_corrections.py` service and related migrations/tests, but it is a large integration unit and must not be merged blindly.
- The current correction payload validates piece IDs and existing piece states; the reviewed implementation does not yet expose a clearly separate add-piece/remove-piece operation for already-posted returns. This remains an implementation gap to design and cover with tests.
- The reviewed production-date correction path protects the historical consumption snapshot in the safe case and rejects cases that would alter consumption without a supported historical recalculation and financial adjustment. Therefore historical re-calculation and delta settlement remain open work.
- `feature/accounting-sales-purchases` is diverged (13 commits ahead, 131 behind) and touches API, models, returns service, tests, and UI. It requires selective porting/rebase, not direct merge.
- `feature/detailed-return-reports` is diverged (12 ahead, 205 behind); review and port its report module/tests/UI changes selectively.
- `fix/restore-media-integrity` is diverged (3 ahead, 210 behind) and changes only the Windows backup/restore scripts; compare each change against the current `main` scripts before porting.
- Several legacy feature branches are entirely behind `main`; do not merge them. Confirm whether their functionality is already present on `main` first.
- PR #41 has no workflow runs returned for the earlier referenced commit `501d2b1`; this is not evidence of a passing check. Trigger and inspect CI against the actual integration head after the code is assembled.
