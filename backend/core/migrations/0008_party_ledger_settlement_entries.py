"""Permit customer receipts and supplier payments without invoice FK links."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "008_party_ledger_settlement_entries.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0007_invoice_party_ledger")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
