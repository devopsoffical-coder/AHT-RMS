from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0042_require_complete_customer_piece_inspection")]
    operations = [migrations.RunSQL(
        """ALTER TABLE return_piece_details ADD COLUMN consumption_rate_snapshot numeric(14,4) NULL;
           ALTER TABLE return_piece_details ADD CONSTRAINT return_piece_consumption_rate_nonnegative CHECK (consumption_rate_snapshot IS NULL OR consumption_rate_snapshot >= 0);""",
        """ALTER TABLE return_piece_details DROP CONSTRAINT return_piece_consumption_rate_nonnegative;
           ALTER TABLE return_piece_details DROP COLUMN consumption_rate_snapshot;""",
    )]
