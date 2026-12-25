from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0031_item_type")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(
                "ALTER TABLE return_lines ADD COLUMN external_invoice_no varchar(60), ADD COLUMN original_invoice_date date;",
                "ALTER TABLE return_lines DROP COLUMN original_invoice_date, DROP COLUMN external_invoice_no;"
            )],
            state_operations=[
                migrations.AddField("returnline", "external_invoice_no", models.CharField(max_length=60, blank=True, null=True)),
                migrations.AddField("returnline", "original_invoice_date", models.DateField(blank=True, null=True)),
            ],
        ),
    ]
