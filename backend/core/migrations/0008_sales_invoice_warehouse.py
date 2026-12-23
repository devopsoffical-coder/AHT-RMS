from django.db import migrations


SQL = """
ALTER TABLE sales_invoices
  ADD COLUMN IF NOT EXISTS warehouse_id BIGINT REFERENCES warehouses(id);
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0007_document_number_sequences")]
    operations = [migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop)]
