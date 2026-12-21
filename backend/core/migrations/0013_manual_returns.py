"""Allow manually registered returns without an in-system source invoice."""
from django.db import migrations

SQL = "ALTER TABLE return_headers\n  ADD COLUMN IF NOT EXISTS external_invoice_no VARCHAR(60),\n  ADD COLUMN IF NOT EXISTS original_invoice_date DATE,\n  ADD COLUMN IF NOT EXISTS no_invoice_reason TEXT;\n\nUPDATE return_headers rh\nSET original_invoice_date = COALESCE(\n  rh.original_invoice_date,\n  (SELECT si.invoice_date FROM sales_invoices si WHERE si.id = rh.original_sales_invoice_id),\n  (SELECT pi.invoice_date FROM purchase_invoices pi WHERE pi.id = rh.original_purchase_invoice_id),\n  rh.request_date\n)\nWHERE rh.original_invoice_date IS NULL;\n\nDO $$\nDECLARE constraint_name text;\nBEGIN\n  FOR constraint_name IN\n    SELECT conname\n    FROM pg_constraint\n    WHERE conrelid = 'return_headers'::regclass\n      AND contype = 'c'\n      AND pg_get_constraintdef(oid) ILIKE '%original_sales_invoice_id%'\n  LOOP\n    EXECUTE format('ALTER TABLE return_headers DROP CONSTRAINT %I', constraint_name);\n  END LOOP;\nEND $$;\n\nALTER TABLE return_headers\n  ADD CONSTRAINT return_headers_source_check CHECK (\n    (\n      return_type = 'sales'\n      AND customer_id IS NOT NULL\n      AND supplier_id IS NULL\n      AND original_purchase_invoice_id IS NULL\n      AND (\n        original_sales_invoice_id IS NOT NULL\n        OR (no_invoice_reason IS NOT NULL AND length(trim(no_invoice_reason)) > 0 AND original_invoice_date IS NOT NULL)\n      )\n    )\n    OR\n    (\n      return_type = 'purchase'\n      AND supplier_id IS NOT NULL\n      AND customer_id IS NULL\n      AND original_sales_invoice_id IS NULL\n      AND (\n        original_purchase_invoice_id IS NOT NULL\n        OR (no_invoice_reason IS NOT NULL AND length(trim(no_invoice_reason)) > 0 AND original_invoice_date IS NOT NULL)\n      )\n    )\n  );\n\nCREATE INDEX IF NOT EXISTS idx_return_headers_original_invoice_date\n  ON return_headers(original_invoice_date);\n"


class Migration(migrations.Migration):
    dependencies = [("core", "0012_financial_accounts")]
    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
    ]
