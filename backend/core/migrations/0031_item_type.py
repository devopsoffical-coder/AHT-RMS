from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0030_multi_invoice_return_validation")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE items ADD COLUMN item_type varchar(100) NOT NULL DEFAULT '';",
                    "ALTER TABLE items DROP COLUMN item_type;",
                ),
            ],
            state_operations=[
                migrations.AddField(
                    model_name="item",
                    name="item_type",
                    field=models.CharField(blank=True, default="", max_length=100),
                ),
            ],
        ),
    ]
