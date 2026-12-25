from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0019_merge_item_model")]

    operations = [
        migrations.RunSQL(
            sql="""
                CREATE TABLE return_goods_control (
                    id smallint PRIMARY KEY CHECK (id = 1),
                    enabled_at timestamptz NOT NULL
                );
                INSERT INTO return_goods_control (id, enabled_at)
                VALUES (1, CURRENT_TIMESTAMP);
            """,
            reverse_sql="DROP TABLE return_goods_control;",
        ),
    ]
