from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("core", "0019_merge_item_model")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(
                sql="ALTER TABLE return_lines ADD COLUMN IF NOT EXISTS source_customer_return_line_id bigint REFERENCES return_lines(id) ON DELETE RESTRICT; CREATE INDEX IF NOT EXISTS return_lines_customer_source_idx ON return_lines(source_customer_return_line_id);",
                reverse_sql=migrations.RunSQL.noop,
            )],
            state_operations=[migrations.AddField(model_name="returnline", name="source_customer_return_line", field=models.ForeignKey(blank=True, null=True, db_column="source_customer_return_line_id", on_delete=django.db.models.deletion.PROTECT, related_name="supplier_return_lines", to="core.returnline"))],
        ),
    ]
