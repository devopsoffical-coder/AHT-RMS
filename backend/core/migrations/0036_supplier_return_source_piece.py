from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0035_remove_item_consumption_basis")]
    operations = [migrations.RunSQL(
        """
        ALTER TABLE return_piece_details
        ADD COLUMN source_customer_piece_id bigint NULL
        REFERENCES return_piece_details(id) ON DELETE RESTRICT;
        CREATE INDEX ix_return_piece_source_customer ON return_piece_details(source_customer_piece_id);
        """,
        """
        DROP INDEX ix_return_piece_source_customer;
        ALTER TABLE return_piece_details DROP COLUMN source_customer_piece_id;
        """,
    )]
