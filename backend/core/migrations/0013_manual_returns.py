"""Allow manually registered returns without an in-system source invoice."""
from django.db import migrations

SQL = r'''ALTER TABLE return_headers\n  ADD COLUMN IF NOT EXISTS external_invoice_no VARCHAR(60),\n  ADD COLUMN IF NOT EXISTS original_invoice_date DATE,\n  ADD COLUMN IF NOT EXISTS no_invoice_reason TEXT;\n\nUPDATE return_headers rh\nSET original_invoice_date = COALESCE(\n  rh.original_invoice_date,\n  (SELECT si.invoice_date FROM sales_invoices si WHERE si.id = rh.original_sales_invoice_id),\n  (SELECT pi.invoice_date FROM purchase_invoices pi WHERE pi.id = rh.original_purchase_invoice_id),\n  rh.request_date\n)\nWHERE rh.original_invoice_date IS NULL;\n\nDO $$\nDECLARE constraint_name text;\nBEGIN\n  FOR constraint_name IN\n    SELECT conname\n    FROM pg_constraint\n    WHERE conrelid = 'return_headers'::regclass\n      AND contype = 'c'\n      AND pg_get_constraintdef(oid) ILIKE '%original_sales_invoice_id%'\n  LOOP\n    EXECUTE format('ALTER TABLE return_headers DROP CONSTRAINT %I', constraint_name);\n  END LOOP;\nEND $$;\n\nALTER TABLE return_headers\n  ADD CONSTRAINT return_headers_source_check CHECK (\n    (\n      return_type = 'sales'\n      AND customer_id IS NOT NULL\n      AND supplier_id IS NULL\n      AND original_purchase_invoice_id IS NULL\n      AND (\n        original_sales_invoice_id IS NOT NULL\n        OR (no_invoice_reason IS NOT NULL AND length(trim(no_invoice_reason)) > 0 AND original_invoice_date IS NOT NULL)\n      )\n    )\n    OR\n    (\n      return_type = 'purchase'\n      AND supplier_id IS NOT NULL\n      AND customer_id IS NULL\n      AND original_sales_invoice_id IS NULL\n      AND (\n        original_purchase_invoice_id IS NOT NULL\n        OR (no_invoice_reason IS NOT NULL AND length(trim(no_invoice_reason)) > 0 AND original_invoice_date IS NOT NULL)\n      )\n    )\n  );\n\n
CREATE OR REPLACE FUNCTION aht_rms_validate_return_header()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $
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
    IF NEW.supplier_id IS NOT NULL OR NEW.original_purchase_invoice_id IS NOT NULL
       OR NEW.customer_id IS NULL THEN
      RAISE EXCEPTION 'Sales return party/source is invalid' USING ERRCODE = '23514';
    END IF;
    IF NEW.original_sales_invoice_id IS NOT NULL THEN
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
    ELSIF NEW.original_invoice_date IS NULL OR NEW.no_invoice_reason IS NULL
       OR length(trim(NEW.no_invoice_reason)) = 0 THEN
      RAISE EXCEPTION 'Manual sales return requires original date and no-invoice reason'
        USING ERRCODE = '23514';
    END IF;
  ELSIF NEW.return_type = 'purchase' THEN
    IF NEW.customer_id IS NOT NULL OR NEW.original_sales_invoice_id IS NOT NULL
       OR NEW.supplier_id IS NULL THEN
      RAISE EXCEPTION 'Purchase return party/source is invalid' USING ERRCODE = '23514';
    END IF;
    IF NEW.original_purchase_invoice_id IS NOT NULL THEN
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
    ELSIF NEW.original_invoice_date IS NULL OR NEW.no_invoice_reason IS NULL
       OR length(trim(NEW.no_invoice_reason)) = 0 THEN
      RAISE EXCEPTION 'Manual purchase return requires original date and no-invoice reason'
        USING ERRCODE = '23514';
    END IF;
  ELSE
    RAISE EXCEPTION 'Unknown return type' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$;

DROP TRIGGER IF EXISTS trg_aht_rms_validate_return_header ON return_headers;
CREATE TRIGGER trg_aht_rms_validate_return_header
BEFORE INSERT OR UPDATE OF return_type, customer_id, supplier_id,
  original_sales_invoice_id, original_purchase_invoice_id, branch_id, warehouse_id,
  original_invoice_date, no_invoice_reason
ON return_headers
FOR EACH ROW EXECUTE FUNCTION aht_rms_validate_return_header();

CREATE INDEX IF NOT EXISTS idx_return_headers_original_invoice_date\n  ON return_headers(original_invoice_date);\n'''



class Migration(migrations.Migration):
    dependencies = [("core", "0012_financial_accounts")]
    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
    ]
