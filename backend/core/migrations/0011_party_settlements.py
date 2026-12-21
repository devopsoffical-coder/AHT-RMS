"""Create customer receipt and supplier payment vouchers with allocations."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "011_party_settlements.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0010_merge_invoice_party_ledger_and_posting")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
