from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [("core", "0024_network_configurations")]
    operations = [migrations.RunSQL(
        "ALTER TABLE network_configurations ADD COLUMN lan_address varchar(15) NOT NULL DEFAULT '';",
        "ALTER TABLE network_configurations DROP COLUMN lan_address;",
    )]
