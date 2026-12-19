# AHT RMS database schema — migration 002

## Apply order

Run these files against a **disposable PostgreSQL 16 database first**:

1. `database/schema/001_initial_schema.sql`
2. `database/schema/002_integrity_and_balances.sql`
3. `database/schema/003_posted_return_quantity_reservation.sql`

Do not run migration 002 against a production database until the full test checklist below passes and a backup exists. The SQL migrations use transactions; PostgreSQL rolls back a failed script transaction.

## What migrations 002 and 003 add

- Optional idempotency keys with unique indexes for return headers, customer balance transactions, and stock movements. Application posting services must always supply a stable key; the database cannot infer the same business request across retries.
- Validation that the selected warehouse belongs to the return branch.
- Validation that sales/purchase returns refer to a posted source invoice for the same customer/supplier and branch.
- Validation that each return line refers to a source invoice line, has the same item and original price/cost snapshot, and does not exceed the remaining returnable source quantity.
- A unique source invoice line per return document.
- Protection against editing return lines after approval, posting, or cancellation.
- Protection against approving/posting a return before every requested quantity has been classified as accepted or rejected.
- Protection against posting a return before approval.
- `posted_at` timestamp on posted returns.
- `v_customer_credit_balances` view, including customer opening balance and immutable ledger movements.
- `v_stock_balances` view, derived from stock movement history.
- Migration 003 changes source-line reservation math: open returns reserve requested quantities, while posted returns consume only accepted quantities. Rejected quantities are released for a later return request.

## Important application responsibilities still required

Database constraints are a safety net, not a replacement for transactional business services. The Django services must:

- Wrap approval and posting in `transaction.atomic()` and lock the return, source invoice lines, customer/supplier credit balance, and affected stock rows as appropriate.
- Recalculate and persist return calculation snapshots from the applicable policy; never trust client-submitted totals.
- Create the customer/supplier credit transaction, stock movement, and return status transition in one transaction.
- Enforce that the sum of credit usage and cash refunds never exceeds the available credit. The current schema does not yet have a database trigger for this cross-ledger aggregate.
- Ensure stock does not become negative where the business policy forbids it. The current stock view reports balances but does not itself prevent negative balances.
- Supply idempotency keys on every posting/credit/refund/movement operation.
- Write audit log entries in the same transaction as the operation.
- Handle supplier credit/settlement rules; the supplier return ledger is not yet fully designed.

## Validation checklist

Run on a fresh disposable database and record the PostgreSQL version and results:

1. Both SQL files apply without errors.
2. A return cannot reference a draft/cancelled source invoice.
3. A return cannot use an invoice from another customer/supplier or branch.
4. A return cannot use a warehouse from another branch.
5. A return line cannot reference a line from another invoice or a different item.
6. The original unit price/cost snapshot must match the source invoice line.
7. Two active return requests cannot collectively exceed the source invoice line quantity.
8. A return cannot be approved while any line has unclassified quantity.
9. A return cannot be posted before approval.
10. Lines cannot be changed after approval/posting/cancellation.
11. Reusing an idempotency key fails with a unique constraint violation.
12. Customer credit and stock balance views return the expected ledger-derived totals.
13. A posted return reserves only accepted quantities; rejected quantities can be returned later.

## Current verification status

The migration files have been reviewed and committed to GitHub, but **have not been executed against PostgreSQL in this environment**. No claim is made that SQL execution, Docker startup, or the checklist has passed. The local execution environment used for this work does not currently expose `psql` or `docker`. The Django ORM mappings, migration, supplier settlement API, Arabic UI, and PostgreSQL integration assertions have been added; the next step is to confirm the latest CI run passes and complete Windows/LAN acceptance testing.
