-- Add warehouse assignment to sales invoices so posting can issue stock from an explicit store.
ALTER TABLE sales_invoices
  ADD COLUMN IF NOT EXISTS warehouse_id BIGINT REFERENCES warehouses(id);
