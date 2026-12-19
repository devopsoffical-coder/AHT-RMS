-- Migration 005: preserve historical inventory cost for sales returns.
-- Existing rows remain NULL until a trusted historical cost is backfilled.
-- The application blocks posting accepted sales returns with a NULL cost.
BEGIN;
ALTER TABLE sales_invoice_lines
  ADD COLUMN IF NOT EXISTS original_unit_cost NUMERIC(14,4)
  CHECK (original_unit_cost IS NULL OR original_unit_cost >= 0);
ALTER TABLE return_lines
  ADD COLUMN IF NOT EXISTS original_unit_cost NUMERIC(14,4)
  CHECK (original_unit_cost IS NULL OR original_unit_cost >= 0);
COMMENT ON COLUMN sales_invoice_lines.original_unit_cost IS
  'Historical inventory unit cost at the time the sales invoice was posted; NULL means unknown.';
COMMENT ON COLUMN return_lines.original_unit_cost IS
  'Immutable historical inventory unit cost snapshot copied from the source sales invoice line.';
COMMIT;
