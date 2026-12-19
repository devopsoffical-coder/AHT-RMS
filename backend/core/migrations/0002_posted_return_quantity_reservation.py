"""Release rejected quantities from posted return source reservations."""
from pathlib import Path

from django.db import migrations


SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "003_posted_return_quantity_reservation.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0001_apply_postgresql_schema")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
