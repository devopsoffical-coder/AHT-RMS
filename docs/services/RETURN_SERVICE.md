# AHT RMS Return Service

The first transactional service layer lives in `backend/core/services/returns.py`.

## Implemented operations

- `inspect_return_line`: classifies the full requested quantity into accepted and rejected quantities. A rejection reason is mandatory when any quantity is rejected.
- `calculate_return`: requires a completed inspection and stores a calculation snapshot for each return line.
- `approve_return`: allows approval only after every return line has a saved calculation.
- `post_return`: posts stock movements and, for sales returns, customer credit in one database transaction. It uses row locks and deterministic idempotency keys.
- `use_customer_credit`: supports partial credit use against a new document.
- `refund_customer_credit`: supports partial cash refunds.
- `customer_available_credit`: derives the balance from the immutable customer balance transaction ledger.

## Consumption calculation

- Completed calendar months are calculated from the original invoice date to the calculation date.
- Tier 1 applies during the first completed-month interval; the tier number follows the completed month, capped at 12.
- The 12 configured tiers are selected directly; tiers are not accumulated.
- A percentage tier is applied to original unit price multiplied by accepted quantity.
- A fixed tier is applied per accepted unit.
- More than 12 completed months requires a manual total consumption amount and a reason.
- Consumption is capped at accepted gross value; customer due is accepted gross minus consumption.
- All money values are rounded to two decimals using half-up rounding.
- Rejected quantities do not create customer credit or stock movements.
- Calculation rows preserve the policy rule ID, invoice date, calculation date, applied tier, rate, and amounts.

If no active policy effective on the original invoice date exists, the service currently applies zero consumption. This is a deliberate safe default for this first service implementation and should be confirmed against the final operating policy before production.

## Posting rules

- The return must be approved and have a warehouse.
- Sales return: accepted quantities increase warehouse stock; the calculated customer due is added to customer credit.
- Purchase return: accepted quantities decrease warehouse stock and are checked against available on-hand stock while the warehouse row is locked.
- Repeated posting of an already-posted return with the same idempotency key returns the existing result without duplicating movements.
- Rejected quantities have no stock or balance effect.
- All effects and the status transition are in the same transaction; any error rolls back all effects.

## Current scope limitations

- Purchase returns currently post the inventory decrease only. A supplier-credit ledger and supplier-credit settlement flow are not yet present in the database schema.
- The sales invoice line schema does not retain original inventory cost, so a sales-return stock movement currently records zero unit cost. This does not provide inventory valuation accounting.
- REST API endpoints and the first React return-workflow screens are now connected. Manual end-to-end acceptance on a Windows server is still pending.
- No supplier settlement, payment gateway, or general ledger posting is implemented.

These limitations must be addressed before describing AHT RMS as production-ready.

## Current implementation status\n\n- The backend API supports authenticated dashboard metrics, lookups, posted-invoice search, return intake, return detail, line inspection, calculation, approval, posting, and customer credit use/refund.\n- The React dashboard is connected to live API data and supports return intake, inspection, manual consumption input, calculation, approval, and posting.\n- The consumption-policy screen manages 12 monthly tiers and creates dated policy versions. Historical calculations use the policy effective on the original invoice date and retain their own snapshots.\n- The API uses Django session authentication. Create the local operator with `scripts/create-admin-windows.ps1`, sign in at `/admin/`, then use the dashboard.\n- The current UI includes customer credit balance lookup and partial use/refund actions. A supplier-credit ledger and reports remain outstanding.\n\n## PostgreSQL tests

Run from the `backend` directory:

```bash
python manage.py test core --verbosity 2
```

The test suite uses PostgreSQL because the schema relies on PostgreSQL triggers, constraints, and views.
