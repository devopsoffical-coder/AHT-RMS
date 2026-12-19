-- AHT RMS database hardening migration 002.
-- Apply only after 001_initial_schema.sql.
-- This migration adds idempotency, source-line validation, approval completeness,
-- and read-only balance views. Business posting must still run in DB transactions.

BEGIN;

ALTER TABLE return_headers
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100),
  ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ;

CREATE UNIQUE INDEX IF NOT EXISTS uq_return_headers_idempotency
  ON return_headers(idempotency_key)
  WHERE idempotency_key IS NOT NULL;

ALTER TABLE customer_balance_transactions
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100);

CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_balance_idempotency
  ON customer_balance_transactions(idempotency_key)
  WHERE idempotency_key IS NOT NULL;

ALTER TABLE stock_movements
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100);

CREATE UNIQUE INDEX IF NOT EXISTS uq_stock_movements_idempotency
  ON stock_movements(idempotency_key)
  WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_return_headers_sales_invoice
  ON return_headers(original_sales_invoice_id)
  WHERE original_sales_invoice_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_return_headers_purchase_invoice
  ON return_headers(original_purchase_invoice_id)
  WHERE original_purchase_invoice_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_return_lines_return_item
  ON return_lines(return_id, item_id);

-- One source invoice line may appear only once within a single return.
CREATE UNIQUE INDEX IF NOT EXISTS uq_return_line_source_per_return
  ON return_lines(return_id, original_invoice_line_id)
  WHERE original_invoice_line_id IS NOT NULL;

-- A warehouse used by a return must belong to the selected branch.
CREATE OR REPLACE FUNCTION aht_rms_validate_return_header()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_warehouse_branch BIGINT;
BEGIN
  IF TG_OP = 'INSERT' AND NEW.status <> 'received' THEN
    RAISE EXCEPTION 'A new return must start in received status'
      USING ERRCODE = '23514';
  END IF;

  IF NEW.warehouse_id IS NOT NULL THEN
    SELECT branch_id INTO v_warehouse_branch
    FROM warehouses WHERE id = NEW.warehouse_id;

    IF v_warehouse_branch IS NULL OR v_warehouse_branch <> NEW.branch_id THEN
      RAISE EXCEPTION 'Return warehouse must belong to the selected branch'
        USING ERRCODE = '23514';
    END IF;
  END IF;

  IF NEW.return_type = 'sales' THEN
    IF NOT EXISTS (
      SELECT 1 FROM sales_invoices si
      WHERE si.id = NEW.original_sales_invoice_id
        AND si.customer_id = NEW.customer_id
        AND si.branch_id = NEW.branch_id
        AND si.status = 'posted'
    ) THEN
      RAISE EXCEPTION 'Sales return must reference a posted invoice for the same customer and branch'
        USING ERRCODE = '23514';
    END IF;
  ELSE
    IF NOT EXISTS (
      SELECT 1 FROM purchase_invoices pi
      WHERE pi.id = NEW.original_purchase_invoice_id
        AND pi.supplier_id = NEW.supplier_id
        AND pi.branch_id = NEW.branch_id
        AND pi.status = 'posted'
    ) THEN
      RAISE EXCEPTION 'Purchase return must reference a posted invoice for the same supplier and branch'
        USING ERRCODE = '23514';
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_aht_rms_validate_return_header ON return_headers;
CREATE TRIGGER trg_aht_rms_validate_return_header
BEFORE INSERT OR UPDATE OF return_type, customer_id, supplier_id,
  original_sales_invoice_id, original_purchase_invoice_id, branch_id, warehouse_id
ON return_headers
FOR EACH ROW EXECUTE FUNCTION aht_rms_validate_return_header();

-- Validate that each return line belongs to the original invoice, and that
-- cumulative requested quantities cannot exceed the source invoice line.
-- The source line row lock serializes competing returns for the same line.
CREATE OR REPLACE FUNCTION aht_rms_validate_return_line()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_return_type VARCHAR(10);
  v_sales_invoice_id BIGINT;
  v_purchase_invoice_id BIGINT;
  v_source_item_id BIGINT;
  v_source_qty NUMERIC(14,3);
  v_source_price NUMERIC(14,2);
  v_other_requested NUMERIC(14,3);
BEGIN
  SELECT return_type, original_sales_invoice_id, original_purchase_invoice_id
    INTO v_return_type, v_sales_invoice_id, v_purchase_invoice_id
  FROM return_headers
  WHERE id = NEW.return_id
  FOR UPDATE;

  IF v_return_type IS NULL THEN
    RAISE EXCEPTION 'Return header does not exist' USING ERRCODE = '23503';
  END IF;

  IF EXISTS (
    SELECT 1 FROM return_headers
    WHERE id = NEW.return_id AND status IN ('approved', 'posted', 'cancelled')
  ) THEN
    RAISE EXCEPTION 'Lines of an approved, posted, or cancelled return are immutable'
      USING ERRCODE = '23514';
  END IF;

  IF NEW.original_invoice_line_id IS NULL THEN
    RAISE EXCEPTION 'Original invoice line is required' USING ERRCODE = '23514';
  END IF;

  IF v_return_type = 'sales' THEN
    SELECT item_id, quantity, unit_price
      INTO v_source_item_id, v_source_qty, v_source_price
    FROM sales_invoice_lines
    WHERE id = NEW.original_invoice_line_id
      AND invoice_id = v_sales_invoice_id
    FOR UPDATE;
  ELSE
    SELECT item_id, quantity, unit_cost
      INTO v_source_item_id, v_source_qty, v_source_price
    FROM purchase_invoice_lines
    WHERE id = NEW.original_invoice_line_id
      AND invoice_id = v_purchase_invoice_id
    FOR UPDATE;
  END IF;

  IF v_source_item_id IS NULL THEN
    RAISE EXCEPTION 'Return line must reference a line in its original invoice'
      USING ERRCODE = '23514';
  END IF;

  IF NEW.item_id <> v_source_item_id THEN
    RAISE EXCEPTION 'Return item does not match the original invoice line'
      USING ERRCODE = '23514';
  END IF;

  IF NEW.original_unit_price <> v_source_price THEN
    RAISE EXCEPTION 'Return price/cost snapshot must match the original invoice line'
      USING ERRCODE = '23514';
  END IF;

  SELECT COALESCE(SUM(rl.requested_quantity), 0)
    INTO v_other_requested
  FROM return_lines rl
  JOIN return_headers rh ON rh.id = rl.return_id
  WHERE rl.original_invoice_line_id = NEW.original_invoice_line_id
    AND rh.return_type = v_return_type
    AND rh.status NOT IN ('cancelled', 'rejected')
    AND rl.id IS DISTINCT FROM NEW.id
    AND rl.return_id IS DISTINCT FROM NEW.return_id;

  IF v_other_requested + NEW.requested_quantity > v_source_qty THEN
    RAISE EXCEPTION 'Total requested return quantity exceeds the original invoice quantity'
      USING ERRCODE = '23514';
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_aht_rms_validate_return_line ON return_lines;
CREATE TRIGGER trg_aht_rms_validate_return_line
BEFORE INSERT OR UPDATE OF return_id, item_id, original_invoice_line_id,
  requested_quantity, original_unit_price
ON return_lines
FOR EACH ROW EXECUTE FUNCTION aht_rms_validate_return_line();

-- A return cannot be approved or posted until every requested unit has been
-- classified as accepted or rejected. Posting is only allowed after approval.
CREATE OR REPLACE FUNCTION aht_rms_validate_return_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_line_count BIGINT;
  v_incomplete_count BIGINT;
BEGIN
  IF OLD.status IS DISTINCT FROM NEW.status AND NOT (
    (OLD.status = 'received' AND NEW.status IN ('inspecting', 'rejected', 'cancelled'))
    OR (OLD.status = 'inspecting' AND NEW.status IN ('calculated', 'rejected', 'cancelled'))
    OR (OLD.status = 'calculated' AND NEW.status IN ('approved', 'rejected', 'cancelled'))
    OR (OLD.status = 'approved' AND NEW.status IN ('posted', 'cancelled'))
  ) THEN
    RAISE EXCEPTION 'Invalid return status transition: % -> %', OLD.status, NEW.status
      USING ERRCODE = '23514';
  END IF;

  IF NEW.status IN ('approved', 'posted') AND OLD.status IS DISTINCT FROM NEW.status THEN
    SELECT COUNT(*),
           COUNT(*) FILTER (
             WHERE accepted_quantity + rejected_quantity <> requested_quantity
           )
      INTO v_line_count, v_incomplete_count
    FROM return_lines
    WHERE return_id = NEW.id;

    IF v_line_count = 0 OR v_incomplete_count > 0 THEN
      RAISE EXCEPTION 'All return lines must be fully inspected before approval or posting'
        USING ERRCODE = '23514';
    END IF;
  END IF;

  IF NEW.status = 'posted' AND OLD.status <> 'approved' THEN
    RAISE EXCEPTION 'A return must be approved before posting'
      USING ERRCODE = '23514';
  END IF;

  IF NEW.status = 'posted' AND NEW.posted_at IS NULL THEN
    NEW.posted_at := now();
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_aht_rms_validate_return_transition ON return_headers;
CREATE TRIGGER trg_aht_rms_validate_return_transition
BEFORE UPDATE OF status ON return_headers
FOR EACH ROW EXECUTE FUNCTION aht_rms_validate_return_transition();

-- Current customer credit is derived from the immutable transaction ledger.
-- direction=1 adds credit; direction=-1 consumes/refunds/reverses credit.
CREATE OR REPLACE VIEW v_customer_credit_balances AS
SELECT
  c.id AS customer_id,
  c.code AS customer_code,
  c.name AS customer_name,
  (COALESCE(c.opening_balance, 0) + COALESCE(SUM(t.amount * t.direction), 0))::NUMERIC(14,2) AS available_credit
FROM customers c
LEFT JOIN customer_balance_transactions t ON t.customer_id = c.id
GROUP BY c.id, c.code, c.name;

-- Current stock is derived from the movement ledger, not a separately edited
-- quantity field. direction=1 increases stock; direction=-1 decreases stock.
CREATE OR REPLACE VIEW v_stock_balances AS
SELECT
  sm.warehouse_id,
  w.branch_id,
  sm.item_id,
  i.code AS item_code,
  i.name AS item_name,
  SUM(sm.quantity * sm.direction)::NUMERIC(14,3) AS on_hand_quantity
FROM stock_movements sm
JOIN warehouses w ON w.id = sm.warehouse_id
JOIN items i ON i.id = sm.item_id
GROUP BY sm.warehouse_id, w.branch_id, sm.item_id, i.code, i.name;

COMMIT;
