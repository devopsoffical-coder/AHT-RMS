"""Create HR payroll, advances, penalties, leave and audit tables."""
from pathlib import Path
from django.db import migrations

SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "018_hr_operations.sql"


class Migration(migrations.Migration):
    dependencies = [("core", "0056_hr_foundation")]
    operations = [
        migrations.RunSQL(
            sql=SQL_FILE.read_text(encoding="utf-8"),
            reverse_sql="""
                DROP TABLE IF EXISTS hr_audit_events;
                DROP TABLE IF EXISTS hr_leave_requests;
                DROP TABLE IF EXISTS hr_penalties;
                DROP TABLE IF EXISTS hr_advances;
                DROP TABLE IF EXISTS hr_payroll_entries;
                DROP TABLE IF EXISTS hr_payroll_periods;
            """,
        ),
    ]
