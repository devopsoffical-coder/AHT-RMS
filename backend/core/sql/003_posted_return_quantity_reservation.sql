-- Migration 003: release rejected quantities from posted returns.
-- Open returns reserve their requested quantities; posted returns consume only
-- accepted quantities, allowing a customer to resubmit previously rejected goods.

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
  v_other_reserved NUMERIC(14,3);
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
    RAISE EXCEPTION 'Return price/cost snapshot must match the source invoice line'
      USING ERRCODE = '23514';
  END IF;

  SELECT COALESCE(SUM(
    CASE WHEN rh.status = 'posted'
      THEN rl.accepted_quantity
      ELSE rl.requested_quantity
    END
  ), 0)
    INTO v_other_reserved
  FROM return_lines rl
  JOIN return_headers rh ON rh.id = rl.return_id
  WHERE rl.original_invoice_line_id = NEW.original_invoice_line_id
    AND rh.return_type = v_return_type
    AND rh.status NOT IN ('cancelled', 'rejected')
    AND rl.id IS DISTINCT FROM NEW.id
    AND rl.return_id IS DISTINCT FROM NEW.return_id;

  IF v_other_reserved + NEW.requested_quantity > v_source_qty THEN
    RAISE EXCEPTION 'Total reserved return quantity exceeds the remaining original invoice quantity'
      USING ERRCODE = '23514';
  END IF;

  RETURN NEW;
END;
$$;
