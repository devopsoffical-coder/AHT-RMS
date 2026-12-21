"""Register granular read permissions for the AI assistant's read-only tools."""
from django.db import migrations


PERMISSIONS = [
    ("view_ai_dashboard", "Can read dashboard data through the AI assistant"),
    ("view_ai_returns", "Can read returns data through the AI assistant"),
    ("view_ai_invoices", "Can read invoice data through the AI assistant"),
    ("view_ai_stock", "Can read stock data through the AI assistant"),
]


def create_permissions(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    db = schema_editor.connection.alias
    content_type, _ = ContentType.objects.using(db).get_or_create(
        app_label="core", model="returnheader"
    )
    for codename, name in PERMISSIONS:
        Permission.objects.using(db).get_or_create(
            content_type_id=content_type.pk, codename=codename,
            defaults={"name": name},
        )


def remove_permissions(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    db = schema_editor.connection.alias
    content_type = ContentType.objects.using(db).filter(
        app_label="core", model="returnheader"
    ).first()
    if content_type:
        Permission.objects.using(db).filter(
            content_type_id=content_type.pk,
            codename__in=[item[0] for item in PERMISSIONS],
        ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0016_company_profile"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]
    operations = [
        migrations.RunPython(create_permissions, remove_permissions),
    ]
