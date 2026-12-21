from pathlib import Path

from django.db import migrations


SQL = (Path(__file__).resolve().parents[1] / "sql" / "003_document_number_sequences.sql").read_text(encoding="utf-8")


class Migration(migrations.Migration):
    dependencies = [("core", "0006_initial")]
    operations = [migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop)]
