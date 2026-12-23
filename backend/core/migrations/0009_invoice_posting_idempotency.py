from django.db import migrations


SQL = """
ALTER TABLE sales_invoices
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100),
  ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ;
CREATE UNIQUE INDEX IF NOT EXISTS uq_sales_invoice_idempotency
  ON sales_invoices(idempotency_key) WHERE idempotency_key IS NOT NULL;

ALTER TABLE purchase_invoices
  ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(100),
  ADD COLUMN IF NOT EXISTS posted_at TIMESTAMPTZ;
CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_invoice_idempotency
  ON purchase_invoices(idempotency_key) WHERE idempotency_key IS NOT NULL;
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0008_sales_invoice_warehouse")]
    operations = [migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop)]
