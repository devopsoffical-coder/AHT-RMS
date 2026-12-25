from pathlib import Path

from django.db import migrations


SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
FORWARD_SQL = (SQL_DIR / "017_network_configurations.sql").read_text(encoding="utf-8")
REVERSE_SQL = (SQL_DIR / "017_drop_network_configurations.sql").read_text(encoding="utf-8")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0023_stock_balance_valuation"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
