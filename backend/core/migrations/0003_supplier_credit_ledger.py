"""Create supplier credit ledger and balance view."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "004_supplier_credit_ledger.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0002_posted_return_quantity_reservation")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
