"""Record unmanaged core model state without issuing database DDL.

The PostgreSQL schema is owned by the versioned SQL migrations (0001-0005).
All mapped core models use managed=False, so this migration updates Django's
historical model state only. It intentionally performs no database operations.
"""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0005_ledger_immutability"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="AuditLog",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("entity_type", models.CharField(max_length=60)),
                        ("entity_id", models.BigIntegerField()),
                        ("action", models.CharField(max_length=40)),
                        ("details", models.JSONField(default=dict)),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                    ],
                    options={"db_table": "audit_logs", "managed": False},
                ),
                migrations.CreateModel(
                    name="Branch",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("code", models.CharField(max_length=30, unique=True)),
                        ("name", models.CharField(max_length=160)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "branches", "ordering": ["code"], "managed": False},
                ),
                migrations.CreateModel(
                    name="Customer",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("code", models.CharField(max_length=40, unique=True)),
                        ("name", models.CharField(max_length=200)),
                        ("phone", models.CharField(blank=True, max_length=40, null=True)),
                        ("address", models.TextField(blank=True, null=True)),
                        ("opening_balance", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "customers", "ordering": ["name"], "managed": False},
                ),
                migrations.CreateModel(
                    name="CustomerBalanceTransaction",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("transaction_type", models.CharField(choices=[("return_credit", "إضافة رصيد مرتجع"), ("purchase_use", "استخدام رصيد"), ("cash_refund", "استرداد نقدي"), ("adjustment", "تسوية"), ("reversal", "عكس حركة")], max_length=20)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("direction", models.SmallIntegerField()),
                        ("reference_no", models.CharField(blank=True, max_length=60, null=True)),
                        ("notes", models.TextField(blank=True, null=True)),
                        ("idempotency_key", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                    ],
                    options={"db_table": "customer_balance_transactions", "managed": False},
                ),
                migrations.CreateModel(
                    name="CustomerCreditUsage",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("document_reference", models.CharField(max_length=60)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                    ],
                    options={"db_table": "customer_credit_usages", "managed": False},
                ),
                migrations.CreateModel(
                    name="CustomerRefund",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("refund_no", models.CharField(max_length=50, unique=True)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("payment_method", models.CharField(max_length=20)),
                        ("paid_at", models.DateTimeField()),
                    ],
                    options={"db_table": "customer_refunds", "managed": False},
                ),
                migrations.CreateModel(
                    name="Item",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("code", models.CharField(max_length=50, unique=True)),
                        ("barcode", models.CharField(blank=True, max_length=80, null=True)),
                        ("name", models.CharField(max_length=200)),
                        ("is_active", models.BooleanField(default=True)),
                        ("track_lot", models.BooleanField(default=False)),
                    ],
                    options={"db_table": "items", "ordering": ["name"], "managed": False},
                ),
                migrations.CreateModel(
                    name="ItemCategory",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("name", models.CharField(max_length=120, unique=True)),
                    ],
                    options={"db_table": "item_categories", "ordering": ["name"], "managed": False},
                ),
                migrations.CreateModel(
                    name="ItemConsumptionRule",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("effective_from", models.DateField()),
                        ("effective_to", models.DateField(blank=True, null=True)),
                        ("after_month_12_mode", models.CharField(default="manual", max_length=12)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "item_consumption_rules", "managed": False},
                ),
                migrations.CreateModel(
                    name="ItemConsumptionTier",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("month_number", models.PositiveSmallIntegerField()),
                        ("value_type", models.CharField(max_length=10)),
                        ("value", models.DecimalField(decimal_places=4, max_digits=14)),
                    ],
                    options={"db_table": "item_consumption_tiers", "managed": False},
                ),
                migrations.CreateModel(
                    name="PurchaseInvoice",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("invoice_no", models.CharField(max_length=50, unique=True)),
                        ("invoice_date", models.DateField()),
                        ("status", models.CharField(choices=[("draft", "مسودة"), ("posted", "مرحّلة"), ("cancelled", "ملغاة")], default="posted", max_length=12)),
                        ("total_amount", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                    ],
                    options={"db_table": "purchase_invoices", "managed": False},
                ),
                migrations.CreateModel(
                    name="PurchaseInvoiceLine",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                        ("unit_cost", models.DecimalField(decimal_places=2, max_digits=14)),
                    ],
                    options={"db_table": "purchase_invoice_lines", "managed": False},
                ),
                migrations.CreateModel(
                    name="ReturnCalculation",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("policy_rule_id", models.BigIntegerField(blank=True, null=True)),
                        ("invoice_date_snapshot", models.DateField()),
                        ("calculation_date", models.DateField()),
                        ("elapsed_months", models.IntegerField()),
                        ("applied_tier", models.PositiveSmallIntegerField(blank=True, null=True)),
                        ("consumption_type", models.CharField(blank=True, max_length=10, null=True)),
                        ("consumption_rate_or_unit", models.DecimalField(decimal_places=4, default=0, max_digits=14)),
                        ("accepted_gross", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                        ("consumption_amount", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                        ("customer_due", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                        ("manual_reason", models.TextField(blank=True, null=True)),
                    ],
                    options={"db_table": "return_calculations", "managed": False},
                ),
                migrations.CreateModel(
                    name="ReturnHeader",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("return_no", models.CharField(max_length=50, unique=True)),
                        ("return_type", models.CharField(choices=[("sales", "مرتجع مبيعات"), ("purchase", "مرتجع مشتريات")], max_length=10)),
                        ("request_date", models.DateField()),
                        ("status", models.CharField(choices=[("received", "مستلم"), ("inspecting", "قيد الفحص"), ("calculated", "تم الحساب"), ("approved", "معتمد"), ("posted", "مرحّل"), ("rejected", "مرفوض"), ("cancelled", "ملغي")], default="received", max_length=16)),
                        ("notes", models.TextField(blank=True, null=True)),
                        ("idempotency_key", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                        ("posted_at", models.DateTimeField(blank=True, null=True)),
                    ],
                    options={"db_table": "return_headers", "managed": False},
                ),
                migrations.CreateModel(
                    name="ReturnLine",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("original_invoice_line_id", models.BigIntegerField(blank=True, null=True)),
                        ("requested_quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                        ("accepted_quantity", models.DecimalField(decimal_places=3, default=0, max_digits=14)),
                        ("rejected_quantity", models.DecimalField(decimal_places=3, default=0, max_digits=14)),
                        ("original_unit_price", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                        ("original_unit_cost", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                        ("rejection_reason", models.TextField(blank=True, null=True)),
                    ],
                    options={"db_table": "return_lines", "managed": False},
                ),
                migrations.CreateModel(
                    name="SalesInvoice",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("invoice_no", models.CharField(max_length=50, unique=True)),
                        ("invoice_date", models.DateField()),
                        ("status", models.CharField(choices=[("draft", "مسودة"), ("posted", "مرحّلة"), ("cancelled", "ملغاة")], default="posted", max_length=12)),
                        ("currency_code", models.CharField(default="EGP", max_length=3)),
                        ("total_amount", models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                    ],
                    options={"db_table": "sales_invoices", "managed": False},
                ),
                migrations.CreateModel(
                    name="SalesInvoiceLine",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                        ("unit_price", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("original_unit_cost", models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True)),
                    ],
                    options={"db_table": "sales_invoice_lines", "managed": False},
                ),
                migrations.CreateModel(
                    name="StockMovement",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("movement_type", models.CharField(choices=[("purchase_receipt", "استلام مشتريات"), ("sales_issue", "صرف مبيعات"), ("sales_return", "مرتجع مبيعات"), ("purchase_return", "مرتجع مشتريات"), ("adjustment", "تسوية"), ("reversal", "عكس حركة")], max_length=20)),
                        ("quantity", models.DecimalField(decimal_places=3, max_digits=14)),
                        ("direction", models.SmallIntegerField()),
                        ("unit_cost", models.DecimalField(decimal_places=4, default=0, max_digits=14)),
                        ("reference_no", models.CharField(blank=True, max_length=60, null=True)),
                        ("idempotency_key", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                    ],
                    options={"db_table": "stock_movements", "managed": False},
                ),
                migrations.CreateModel(
                    name="Supplier",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("code", models.CharField(max_length=40, unique=True)),
                        ("name", models.CharField(max_length=200)),
                        ("phone", models.CharField(blank=True, max_length=40, null=True)),
                        ("address", models.TextField(blank=True, null=True)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "suppliers", "ordering": ["name"], "managed": False},
                ),
                migrations.CreateModel(
                    name="SupplierBalanceTransaction",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("transaction_type", models.CharField(choices=[("purchase_return_credit", "رصيد مرتجع مشتريات"), ("settlement_use", "تسوية مع المورد"), ("cash_refund", "استرداد نقدي"), ("adjustment", "تسوية"), ("reversal", "عكس حركة")], max_length=24)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("direction", models.SmallIntegerField()),
                        ("reference_no", models.CharField(blank=True, max_length=60, null=True)),
                        ("notes", models.TextField(blank=True, null=True)),
                        ("idempotency_key", models.CharField(blank=True, max_length=100, null=True, unique=True)),
                    ],
                    options={"db_table": "supplier_balance_transactions", "managed": False},
                ),
                migrations.CreateModel(
                    name="SupplierCreditSettlement",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("created_at", models.DateTimeField(auto_now_add=True)),
                        ("document_reference", models.CharField(max_length=60)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                    ],
                    options={"db_table": "supplier_credit_settlements", "managed": False},
                ),
                migrations.CreateModel(
                    name="SupplierRefund",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("refund_no", models.CharField(max_length=50, unique=True)),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("payment_method", models.CharField(max_length=20)),
                        ("paid_at", models.DateTimeField()),
                    ],
                    options={"db_table": "supplier_refunds", "managed": False},
                ),
                migrations.CreateModel(
                    name="Unit",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("code", models.CharField(max_length=20, unique=True)),
                        ("name", models.CharField(max_length=80)),
                    ],
                    options={"db_table": "units", "managed": False},
                ),
                migrations.CreateModel(
                    name="Warehouse",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("code", models.CharField(max_length=30)),
                        ("name", models.CharField(max_length=160)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "warehouses", "managed": False},
                ),
            ],
        ),
    ]
