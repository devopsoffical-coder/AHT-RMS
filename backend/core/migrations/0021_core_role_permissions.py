from django.db import migrations


CORE_MODELS = [
    "branch", "warehouse", "customer", "supplier", "itemcategory", "unit",
    "item", "itemconsumptionrule", "itemconsumptiontier", "salesinvoice",
    "salesinvoiceline", "purchaseinvoice", "purchaseinvoiceline", "returnheader",
    "returnline", "returncalculation", "customerbalancetransaction",
    "customercreditusage", "customerrefund", "supplierbalancetransaction",
    "suppliercreditsettlement", "supplierrefund", "stockmovement", "auditlog",
    "financialaccount",
]


def create_core_role_permissions(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    database = schema_editor.connection.alias
    actions = ("add", "change", "delete", "view")
    for model_name in CORE_MODELS:
        content_type, _ = ContentType.objects.using(database).get_or_create(
            app_label="core",
            model=model_name,
        )
        for action in actions:
            codename = f"{action}_{model_name}"
            Permission.objects.using(database).get_or_create(
                content_type_id=content_type.pk,
                codename=codename,
                defaults={"name": f"Can {action} {model_name}"},
            )
        if model_name == "auditlog":
            for codename, name in (
                ("view_financialaccount", "Can view financial accounts"),
                ("change_financialaccount", "Can manage financial accounts"),
            ):
                Permission.objects.using(database).get_or_create(
                    content_type_id=content_type.pk,
                    codename=codename,
                    defaults={"name": name},
                )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0020_supplier_return_source"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(create_core_role_permissions, migrations.RunPython.noop),
    ]
