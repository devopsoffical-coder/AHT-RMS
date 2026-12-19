"""Add historical inventory-cost snapshots for sales return valuation."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "005_sales_return_cost_snapshot.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0003_supplier_credit_ledger")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
