"""Create atomic goods-and-cash invoice exchange settlements."""
from pathlib import Path
from django.db import migrations

SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "015_invoice_exchange_settlements.sql"

class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0052_allow_audited_requested_quantity_change")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
