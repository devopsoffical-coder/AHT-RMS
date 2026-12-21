"""Add cash and bank account ledgers."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "012_financial_accounts.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0011_party_settlements")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
