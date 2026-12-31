"""Create HR employee master data and work shifts."""
from pathlib import Path
from django.db import migrations

SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "017_hr_foundation.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0055_invoice_correction_guards")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql="""
                DROP TABLE IF EXISTS hr_work_shifts;
                DROP TABLE IF EXISTS hr_employees;
                DROP TABLE IF EXISTS hr_job_titles;
                DROP TABLE IF EXISTS hr_departments;
            """,
        ),
    ]
