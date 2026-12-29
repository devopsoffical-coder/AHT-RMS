from django.db import migrations


FORWARD = """
ALTER TABLE return_calculations
  DROP CONSTRAINT IF EXISTS return_calculations_consumption_type_check;
ALTER TABLE return_calculations
  ADD CONSTRAINT return_calculations_consumption_type_check
  CHECK (consumption_type IN ('percent','fixed','manual','mixed') OR consumption_type IS NULL);
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0050_audited_posted_piece_set_corrections")]
    operations = [migrations.RunSQL(FORWARD, migrations.RunSQL.noop)]
