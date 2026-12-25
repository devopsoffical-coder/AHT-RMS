from pathlib import Path

from django.db import migrations


SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
FORWARD_SQL = (SQL_DIR / "016_stock_balance_valuation.sql").read_text(encoding="utf-8")
REVERSE_SQL = (SQL_DIR / "016_restore_stock_balance_quantity_view.sql").read_text(encoding="utf-8")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0022_customer_credit_balance_excludes_opening_receivable"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
