from pathlib import Path

from django.db import migrations


SQL = (Path(__file__).resolve().parents[1] / "sql" / "015_customer_credit_balance_excludes_opening_receivable.sql").read_text(encoding="utf-8")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0021_core_role_permissions"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
    ]
