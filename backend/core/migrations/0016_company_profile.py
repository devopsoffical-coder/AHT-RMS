"""Add the single-company profile used by first-run setup."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "013_company_profile.sql"


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("core", "0015_manual_return_lines")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
