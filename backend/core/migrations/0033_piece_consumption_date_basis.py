from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0032_return_line_external_invoice")]
    operations = [migrations.RunSQL(
        "ALTER TABLE return_piece_details ADD COLUMN consumption_date_basis varchar(12) NULL CHECK (consumption_date_basis IN ('invoice', 'production'))",
        "ALTER TABLE return_piece_details DROP COLUMN consumption_date_basis",
    )]
