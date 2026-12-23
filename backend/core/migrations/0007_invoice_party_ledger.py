"""Create invoice-linked customer and supplier subledgers."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "007_invoice_party_ledger.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0006_initial")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
