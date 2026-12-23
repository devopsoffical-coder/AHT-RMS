"""Create the cash/goods return settlement ledger."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "014_return_settlements.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0017_ai_read_permissions")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
