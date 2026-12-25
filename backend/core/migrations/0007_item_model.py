from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0006_initial")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql="ALTER TABLE items ADD COLUMN IF NOT EXISTS model varchar(100) NOT NULL DEFAULT '';",
                    reverse_sql=migrations.RunSQL.noop,
                ),
            ],
            state_operations=[
                migrations.AddField(
                    model_name="item",
                    name="model",
                    field=models.CharField(max_length=100, blank=True, default=""),
                ),
            ],
        ),
    ]
