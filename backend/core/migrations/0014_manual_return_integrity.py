"""Permit manual return headers in the database integrity trigger."""
from django.db import migrations

SQL = r'''CREATE OR REPLACE FUNCTION aht_rms_validate_return_header()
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
$$;

DROP TRIGGER IF EXISTS trg_aht_rms_validate_return_header ON return_headers;
CREATE TRIGGER trg_aht_rms_validate_return_header
BEFORE INSERT OR UPDATE OF return_type, customer_id, supplier_id,
  original_sales_invoice_id, original_purchase_invoice_id, branch_id, warehouse_id,
  original_invoice_date, no_invoice_reason
ON return_headers
FOR EACH ROW EXECUTE FUNCTION aht_rms_validate_return_header();'''



class Migration(migrations.Migration):
    dependencies = [("core", "0013_manual_returns")]
    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
    ]
