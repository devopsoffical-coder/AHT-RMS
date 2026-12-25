from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [("core", "0028_piece_calculation_snapshots")]
    operations = [migrations.RunSQL(
        "ALTER TABLE return_piece_code_sequences DROP CONSTRAINT ck_return_piece_sequence; ALTER TABLE return_piece_code_sequences ADD CONSTRAINT ck_return_piece_sequence CHECK (last_number BETWEEN 0 AND 999999);",
        "ALTER TABLE return_piece_code_sequences DROP CONSTRAINT ck_return_piece_sequence; ALTER TABLE return_piece_code_sequences ADD CONSTRAINT ck_return_piece_sequence CHECK (last_number BETWEEN 0 AND 999999) NOT VALID;"
    )]
