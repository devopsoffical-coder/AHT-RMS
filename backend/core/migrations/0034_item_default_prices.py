from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0033_piece_consumption_date_basis")]
    operations = [
        migrations.RunSQL(
            sql="""
                ALTER TABLE items ADD COLUMN default_sale_price numeric(14,4) NULL CHECK (default_sale_price >= 0);
                ALTER TABLE items ADD COLUMN default_cost_price numeric(14,4) NULL CHECK (default_cost_price >= 0);
            """,
            reverse_sql="""
                ALTER TABLE items DROP COLUMN default_sale_price;
                ALTER TABLE items DROP COLUMN default_cost_price;
            """,
        ),
    ]
