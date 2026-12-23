from django.db import migrations


SQL = """
CREATE TABLE IF NOT EXISTS document_number_sequences (
  sequence_key VARCHAR(40) PRIMARY KEY,
  prefix VARCHAR(12) NOT NULL,
  next_value BIGINT NOT NULL DEFAULT 1 CHECK (next_value > 0)
);
"""


class Migration(migrations.Migration):
    dependencies = [("core", "0006_initial")]
    operations = [migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop)]
