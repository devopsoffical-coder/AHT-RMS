from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0034_item_default_prices")]
    operations = [
        migrations.RunSQL(
            sql="""
                UPDATE return_piece_details p
                   SET consumption_date_basis = i.consumption_date_basis
                  FROM return_lines l, items i
                 WHERE p.return_line_id = l.id
                   AND l.item_id = i.id
                   AND p.consumption_date_basis IS NULL;
                ALTER TABLE items DROP COLUMN consumption_date_basis;
            """,
            reverse_sql="""
                ALTER TABLE items ADD COLUMN consumption_date_basis varchar(16)
                    NOT NULL DEFAULT 'invoice';
                ALTER TABLE items ADD CONSTRAINT ck_items_consumption_basis
                    CHECK (consumption_date_basis IN ('invoice', 'production'));
            """,
        ),
    ]
