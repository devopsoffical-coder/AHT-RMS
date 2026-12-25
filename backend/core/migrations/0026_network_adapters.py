from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [("core", "0025_network_lan_address")]
    operations = [
        migrations.RunSQL(
            """ALTER TABLE network_configurations
               ADD COLUMN lan_adapter_id varchar(128) NOT NULL DEFAULT '',
               ADD COLUMN lan_adapters jsonb NOT NULL DEFAULT '[]'::jsonb""",
            """ALTER TABLE network_configurations
               DROP COLUMN lan_adapters, DROP COLUMN lan_adapter_id"""
        )
    ]
