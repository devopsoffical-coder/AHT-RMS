"""Apply the versioned PostgreSQL schema as the source of truth.

The Django ORM models are unmanaged mappings because the SQL schema owns DDL.
This migration is intentionally non-atomic: each bundled SQL script contains its
own BEGIN/COMMIT transaction boundary.
"""
from pathlib import Path

from django.db import migrations


SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


def read_sql(filename):
    return (SQL_DIR / filename).read_text(encoding="utf-8")


class Migration(migrations.Migration):
    atomic = False
    initial = True
    dependencies = []
    operations = [
        migrations.RunSQL(
            sql=read_sql("001_initial_schema.sql"),
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            sql=read_sql("002_integrity_and_balances.sql"),
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
