from django.db import migrations


FORWARD = """
CREATE OR REPLACE FUNCTION aht_rms_validate_supplier_return_piece_source()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
  v_destination_return_id BIGINT;
  v_destination_type TEXT;
  v_destination_supplier_id BIGINT;
  v_destination_warehouse_id BIGINT;
  v_destination_source_line_id BIGINT;
  v_destination_item_id BIGINT;
  v_source_line_id BIGINT;
  v_source_status TEXT;
  v_source_type TEXT;
  v_source_warehouse_id BIGINT;
  v_source_supplier_id BIGINT;
  v_source_item_id BIGINT;
  v_source_piece_status TEXT;
BEGIN
  IF NEW.source_customer_piece_id IS NULL THEN
    RETURN NEW;
  END IF;

  SELECT rl.return_id, rh.return_type, rh.supplier_id, rh.warehouse_id,
         rl.source_customer_return_line_id, rl.item_id
    INTO v_destination_return_id, v_destination_type,
         v_destination_supplier_id, v_destination_warehouse_id,
         v_destination_source_line_id, v_destination_item_id
    FROM return_lines rl
    JOIN return_headers rh ON rh.id = rl.return_id
    WHERE rl.id = NEW.return_line_id
    FOR UPDATE OF rl, rh;

  IF NOT FOUND OR v_destination_type <> 'purchase' THEN
    RAISE EXCEPTION 'Source customer pieces can only be assigned to supplier returns'
      USING ERRCODE = '23514';
  END IF;

  -- Serialize reservations for the same customer-return piece.
  PERFORM pg_advisory_xact_lock(NEW.source_customer_piece_id);

  SELECT source_piece.return_line_id, source_piece.inspection_status,
         source_piece.supplier_id, source_line.item_id,
         source_header.return_type, source_header.status,
         source_header.warehouse_id
    INTO v_source_line_id, v_source_piece_status, v_source_supplier_id,
         v_source_item_id, v_source_type, v_source_status,
         v_source_warehouse_id
    FROM return_piece_details source_piece
    JOIN return_lines source_line ON source_line.id = source_piece.return_line_id
    JOIN return_headers source_header ON source_header.id = source_line.return_id
    WHERE source_piece.id = NEW.source_customer_piece_id
    FOR UPDATE OF source_piece;

  IF NOT FOUND
     OR v_source_type <> 'sales'
     OR v_source_status <> 'posted'
     OR v_source_piece_status <> 'accepted'
     OR v_source_supplier_id IS DISTINCT FROM v_destination_supplier_id
     OR v_source_item_id IS DISTINCT FROM v_destination_item_id
     OR v_source_line_id IS DISTINCT FROM v_destination_source_line_id
     OR v_source_warehouse_id IS DISTINCT FROM v_destination_warehouse_id THEN
    RAISE EXCEPTION 'Supplier return piece must reference an accepted, assigned piece from its posted source customer return'
      USING ERRCODE = '23514';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM return_piece_details reserved_piece
    JOIN return_lines reserved_line ON reserved_line.id = reserved_piece.return_line_id
    JOIN return_headers reserved_header ON reserved_header.id = reserved_line.return_id
    WHERE reserved_piece.source_customer_piece_id = NEW.source_customer_piece_id
      AND reserved_piece.id <> COALESCE(NEW.id, 0)
      AND (
        (reserved_header.status IN ('received','inspecting','calculated','approved')
          AND reserved_piece.inspection_status IN ('pending','accepted'))
        OR
        (reserved_header.status = 'posted'
          AND reserved_piece.inspection_status = 'accepted')
      )
  ) THEN
    RAISE EXCEPTION 'Customer-return piece is already reserved by another supplier return'
      USING ERRCODE = '23505';
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_validate_supplier_return_piece_source ON return_piece_details;
CREATE TRIGGER trg_validate_supplier_return_piece_source
BEFORE INSERT OR UPDATE OF return_line_id, source_customer_piece_id
ON return_piece_details
FOR EACH ROW
EXECUTE FUNCTION aht_rms_validate_supplier_return_piece_source();
"""

REVERSE = """
DROP TRIGGER IF EXISTS trg_validate_supplier_return_piece_source ON return_piece_details;
DROP FUNCTION IF EXISTS aht_rms_validate_supplier_return_piece_source();
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0040_guard_posted_return_piece_details")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
