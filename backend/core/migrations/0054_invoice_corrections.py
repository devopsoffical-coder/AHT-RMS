"""Create immutable posted invoice correction documents."""
from pathlib import Path
from django.db import migrations

SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "016_invoice_corrections.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0053_invoice_exchange_settlements")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
