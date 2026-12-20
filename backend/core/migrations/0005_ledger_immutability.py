"""Protect posted financial ledgers and return calculation snapshots."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "006_ledger_immutability.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0004_sales_return_cost_snapshot")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
