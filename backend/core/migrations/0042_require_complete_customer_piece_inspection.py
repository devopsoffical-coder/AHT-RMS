from django.db import migrations


FORWARD = """
CREATE OR REPLACE FUNCTION aht_rms_validate_supplier_return_piece_source()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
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
  v_source_requested NUMERIC(14,3);
  v_source_accepted NUMERIC(14,3);
  v_source_rejected NUMERIC(14,3);
  v_piece_total BIGINT;
  v_piece_accepted BIGINT;
  v_piece_rejected BIGINT;
  v_piece_pending BIGINT;
BEGIN
  IF NEW.source_customer_piece_id IS NULL THEN
    RETURN NEW;
  END IF;

  SELECT rh.return_type, rh.supplier_id, rh.warehouse_id,
         rl.source_customer_return_line_id, rl.item_id
    INTO v_destination_type, v_destination_supplier_id,
         v_destination_warehouse_id, v_destination_source_line_id,
         v_destination_item_id
    FROM return_lines rl
    JOIN return_headers rh ON rh.id = rl.return_id
    WHERE rl.id = NEW.return_line_id
    FOR UPDATE OF rl, rh;

  IF NOT FOUND OR v_destination_type <> 'purchase' THEN
    RAISE EXCEPTION 'Source customer pieces can only be assigned to supplier returns'
      USING ERRCODE = '23514';
  END IF;

  -- Serialize all allocations of this exact source piece.
  PERFORM pg_advisory_xact_lock(NEW.source_customer_piece_id);

  -- Lock the source line before inspecting its complete piece set.
  SELECT source_line.id, source_line.requested_quantity,
         source_line.accepted_quantity, source_line.rejected_quantity,
         source_line.item_id, source_header.return_type,
         source_header.status, source_header.warehouse_id
    INTO v_source_line_id, v_source_requested, v_source_accepted,
         v_source_rejected, v_source_item_id, v_source_type,
         v_source_status, v_source_warehouse_id
    FROM return_lines source_line
    JOIN return_headers source_header ON source_header.id = source_line.return_id
    WHERE source_line.id = v_destination_source_line_id
    FOR UPDATE OF source_line, source_header;

  IF NOT FOUND
     OR v_source_type <> 'sales'
     OR v_source_status <> 'posted'
     OR v_source_item_id IS DISTINCT FROM v_destination_item_id
     OR v_source_warehouse_id IS DISTINCT FROM v_destination_warehouse_id
     OR NOT EXISTS (
       SELECT 1 FROM item_supplier_links
       WHERE item_id = v_source_item_id
         AND supplier_id = v_destination_supplier_id
         AND is_active = TRUE
     ) THEN
    RAISE EXCEPTION 'Supplier return must reference its matching posted customer-return source line'
      USING ERRCODE = '23514';
  END IF;

  SELECT COUNT(*),
         COUNT(*) FILTER (WHERE inspection_status = 'accepted'),
         COUNT(*) FILTER (WHERE inspection_status = 'rejected'),
         COUNT(*) FILTER (WHERE inspection_status = 'pending')
    INTO v_piece_total, v_piece_accepted, v_piece_rejected, v_piece_pending
    FROM return_piece_details
    WHERE return_line_id = v_source_line_id;

  IF v_piece_total::NUMERIC <> v_source_requested
     OR v_piece_accepted::NUMERIC <> v_source_accepted
     OR v_piece_rejected::NUMERIC <> v_source_rejected
     OR v_piece_pending <> 0 THEN
    RAISE EXCEPTION 'Customer return piece inspection must be complete and match all source line quantities'
      USING ERRCODE = '23514';
  END IF;

  SELECT source_piece.supplier_id, source_piece.inspection_status,
         source_piece.return_line_id
    INTO v_source_supplier_id, v_source_piece_status, v_source_line_id
    FROM return_piece_details source_piece
    WHERE source_piece.id = NEW.source_customer_piece_id
    FOR UPDATE;

  IF NOT FOUND
     OR v_source_piece_status <> 'accepted'
     OR v_source_supplier_id IS DISTINCT FROM v_destination_supplier_id
     OR v_source_line_id IS DISTINCT FROM v_destination_source_line_id THEN
    RAISE EXCEPTION 'Supplier return piece must reference an accepted source piece assigned to this supplier'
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
"""

# Downgrade restores the exact function from 0041; the existing trigger remains.
REVERSE = "from django.db import migrations\n\n\nFORWARD = \"\"\"\nCREATE OR REPLACE FUNCTION aht_rms_validate_supplier_return_piece_source()\nRETURNS TRIGGER\nLANGUAGE plpgsql\nAS $$\nDECLARE\n  v_destination_return_id BIGINT;\n  v_destination_type TEXT;\n  v_destination_supplier_id BIGINT;\n  v_destination_warehouse_id BIGINT;\n  v_destination_source_line_id BIGINT;\n  v_destination_item_id BIGINT;\n  v_source_line_id BIGINT;\n  v_source_status TEXT;\n  v_source_type TEXT;\n  v_source_warehouse_id BIGINT;\n  v_source_supplier_id BIGINT;\n  v_source_item_id BIGINT;\n  v_source_piece_status TEXT;\nBEGIN\n  IF NEW.source_customer_piece_id IS NULL THEN\n    RETURN NEW;\n  END IF;\n\n  SELECT rl.return_id, rh.return_type, rh.supplier_id, rh.warehouse_id,\n         rl.source_customer_return_line_id, rl.item_id\n    INTO v_destination_return_id, v_destination_type,\n         v_destination_supplier_id, v_destination_warehouse_id,\n         v_destination_source_line_id, v_destination_item_id\n    FROM return_lines rl\n    JOIN return_headers rh ON rh.id = rl.return_id\n    WHERE rl.id = NEW.return_line_id\n    FOR UPDATE OF rl, rh;\n\n  IF NOT FOUND OR v_destination_type <> 'purchase' THEN\n    RAISE EXCEPTION 'Source customer pieces can only be assigned to supplier returns'\n      USING ERRCODE = '23514';\n  END IF;\n\n  -- Serialize reservations for the same customer-return piece.\n  PERFORM pg_advisory_xact_lock(NEW.source_customer_piece_id);\n\n  SELECT source_piece.return_line_id, source_piece.inspection_status,\n         source_piece.supplier_id, source_line.item_id,\n         source_header.return_type, source_header.status,\n         source_header.warehouse_id\n    INTO v_source_line_id, v_source_piece_status, v_source_supplier_id,\n         v_source_item_id, v_source_type, v_source_status,\n         v_source_warehouse_id\n    FROM return_piece_details source_piece\n    JOIN return_lines source_line ON source_line.id = source_piece.return_line_id\n    JOIN return_headers source_header ON source_header.id = source_line.return_id\n    WHERE source_piece.id = NEW.source_customer_piece_id\n    FOR UPDATE OF source_piece;\n\n  IF NOT FOUND\n     OR v_source_type <> 'sales'\n     OR v_source_status <> 'posted'\n     OR v_source_piece_status <> 'accepted'\n     OR v_source_supplier_id IS DISTINCT FROM v_destination_supplier_id\n     OR v_source_item_id IS DISTINCT FROM v_destination_item_id\n     OR v_source_line_id IS DISTINCT FROM v_destination_source_line_id\n     OR v_source_warehouse_id IS DISTINCT FROM v_destination_warehouse_id THEN\n    RAISE EXCEPTION 'Supplier return piece must reference an accepted, assigned piece from its posted source customer return'\n      USING ERRCODE = '23514';\n  END IF;\n\n  IF EXISTS (\n    SELECT 1\n    FROM return_piece_details reserved_piece\n    JOIN return_lines reserved_line ON reserved_line.id = reserved_piece.return_line_id\n    JOIN return_headers reserved_header ON reserved_header.id = reserved_line.return_id\n    WHERE reserved_piece.source_customer_piece_id = NEW.source_customer_piece_id\n      AND reserved_piece.id <> COALESCE(NEW.id, 0)\n      AND (\n        (reserved_header.status IN ('received','inspecting','calculated','approved')\n          AND reserved_piece.inspection_status IN ('pending','accepted'))\n        OR\n        (reserved_header.status = 'posted'\n          AND reserved_piece.inspection_status = 'accepted')\n      )\n  ) THEN\n    RAISE EXCEPTION 'Customer-return piece is already reserved by another supplier return'\n      USING ERRCODE = '23505';\n  END IF;\n\n  RETURN NEW;\nEND;\n$$;\n\n"


class Migration(migrations.Migration):
    dependencies = [("core", "0041_guard_supplier_return_piece_source")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
