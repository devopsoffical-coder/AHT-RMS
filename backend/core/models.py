from django.db import models
from django.db.models import Q


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        abstract = True


class Branch(TimeStampedModel):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "branches"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Warehouse(models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, db_column="branch_id", related_name="warehouses")
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "warehouses"
        constraints = [models.UniqueConstraint(fields=["branch", "code"], name="uq_warehouse_branch_code")]

    def __str__(self):
        return f"{self.branch.code}/{self.code}"


class Customer(TimeStampedModel):
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "customers"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Supplier(TimeStampedModel):
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "suppliers"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class ItemCategory(models.Model):
    name = models.CharField(max_length=120, unique=True)

    class Meta:
        managed = False
        db_table = "item_categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Unit(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)

    class Meta:
        managed = False
        db_table = "units"

    def __str__(self):
        return self.name


class Item(TimeStampedModel):
    code = models.CharField(max_length=50, unique=True)
    barcode = models.CharField(max_length=80, blank=True, null=True)
    model = models.CharField(max_length=100, blank=True, default="")
    name = models.CharField(max_length=200)
    item_type = models.CharField(max_length=100, blank=True, default="")
    category = models.ForeignKey(ItemCategory, on_delete=models.PROTECT, db_column="category_id", blank=True, null=True)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, db_column="unit_id")
    is_active = models.BooleanField(default=True)
    track_lot = models.BooleanField(default=False)
    warranty_months = models.PositiveSmallIntegerField(blank=True, null=True)
    default_sale_price = models.DecimalField(max_digits=14, decimal_places=4, blank=True, null=True)
    default_cost_price = models.DecimalField(max_digits=14, decimal_places=4, blank=True, null=True)

    class Meta:
        managed = False
        db_table = "items"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class ItemConsumptionRule(TimeStampedModel):
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id", related_name="consumption_rules")
    effective_from = models.DateField()
    effective_to = models.DateField(blank=True, null=True)
    after_month_12_mode = models.CharField(max_length=12, default="manual")
    is_active = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "item_consumption_rules"
        constraints = [
            models.CheckConstraint(condition=Q(after_month_12_mode="manual"), name="ck_consumption_after_12_manual"),
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_consumption_effective_dates"),
            models.UniqueConstraint(fields=["item"], condition=Q(is_active=True), name="uq_item_active_consumption_rule"),
        ]


class ItemConsumptionTier(models.Model):
    rule = models.ForeignKey(ItemConsumptionRule, on_delete=models.CASCADE, db_column="rule_id", related_name="tiers")
    month_number = models.PositiveSmallIntegerField()
    value_type = models.CharField(max_length=10)
    value = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta:
        managed = False
        db_table = "item_consumption_tiers"
        constraints = [
            models.UniqueConstraint(fields=["rule", "month_number"], name="uq_rule_month_tier"),
            models.CheckConstraint(condition=Q(month_number__gte=1, month_number__lte=12), name="ck_tier_month_1_12"),
            models.CheckConstraint(condition=Q(value_type__in=["percent", "fixed"]), name="ck_tier_value_type"),
            models.CheckConstraint(condition=Q(value__gte=0), name="ck_tier_value_nonnegative"),
            models.CheckConstraint(condition=Q(value_type="fixed") | Q(value__lte=100), name="ck_tier_percent_max_100"),
        ]


class SalesInvoice(TimeStampedModel):
    STATUS_CHOICES = [("draft", "مسودة"), ("posted", "مرحّلة"), ("cancelled", "ملغاة")]
    invoice_no = models.CharField(max_length=50, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, db_column="customer_id")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, db_column="branch_id")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, db_column="warehouse_id", blank=True, null=True)
    invoice_date = models.DateField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="posted")
    currency_code = models.CharField(max_length=3, default="EGP")
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)
    posted_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "sales_invoices"


class SalesInvoiceLine(models.Model):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, db_column="invoice_id", related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    original_unit_cost = models.DecimalField(max_digits=14, decimal_places=4, blank=True, null=True)

    class Meta:
        managed = False
        db_table = "sales_invoice_lines"


class PurchaseInvoice(TimeStampedModel):
    STATUS_CHOICES = [("draft", "مسودة"), ("posted", "مرحّلة"), ("cancelled", "ملغاة")]
    invoice_no = models.CharField(max_length=50, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, db_column="branch_id")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, db_column="warehouse_id", blank=True, null=True)
    invoice_date = models.DateField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="posted")
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)
    posted_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "purchase_invoices"


class PurchaseInvoiceLine(models.Model):
    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.PROTECT, db_column="invoice_id", related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        managed = False
        db_table = "purchase_invoice_lines"


class ReturnHeader(TimeStampedModel):
    TYPE_CHOICES = [("sales", "مرتجع مبيعات"), ("purchase", "مرتجع مشتريات")]
    STATUS_CHOICES = [
        ("received", "مستلم"), ("inspecting", "قيد الفحص"), ("calculated", "تم الحساب"),
        ("approved", "معتمد"), ("posted", "مرحّل"), ("rejected", "مرفوض"), ("cancelled", "ملغي"),
    ]
    return_no = models.CharField(max_length=50, unique=True)
    return_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, db_column="customer_id", blank=True, null=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id", blank=True, null=True)
    original_sales_invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, db_column="original_sales_invoice_id", blank=True, null=True)
    original_purchase_invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.PROTECT, db_column="original_purchase_invoice_id", blank=True, null=True)
    external_invoice_no = models.CharField(max_length=60, blank=True, null=True)
    original_invoice_date = models.DateField(blank=True, null=True)
    no_invoice_reason = models.TextField(blank=True, null=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, db_column="branch_id")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, db_column="warehouse_id", blank=True, null=True)
    request_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="received")
    notes = models.TextField(blank=True, null=True)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)
    posted_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "return_headers"


class ReturnLine(models.Model):
    return_header = models.ForeignKey(ReturnHeader, on_delete=models.PROTECT, db_column="return_id", related_name="lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id")
    original_invoice_line_id = models.BigIntegerField(blank=True, null=True)
    external_invoice_no = models.CharField(max_length=60, blank=True, null=True)
    original_invoice_date = models.DateField(blank=True, null=True)
    source_customer_return_line = models.ForeignKey("self", on_delete=models.PROTECT, db_column="source_customer_return_line_id", blank=True, null=True, related_name="supplier_return_lines")
    requested_quantity = models.DecimalField(max_digits=14, decimal_places=3)
    accepted_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    rejected_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    original_unit_price = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    original_unit_cost = models.DecimalField(max_digits=14, decimal_places=4, blank=True, null=True)
    rejection_reason = models.TextField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "return_lines"


class ReturnCalculation(TimeStampedModel):
    return_line = models.OneToOneField(ReturnLine, on_delete=models.PROTECT, db_column="return_line_id", related_name="calculation")
    policy_rule_id = models.BigIntegerField(blank=True, null=True)
    invoice_date_snapshot = models.DateField()
    calculation_date = models.DateField()
    elapsed_months = models.IntegerField()
    applied_tier = models.PositiveSmallIntegerField(blank=True, null=True)
    consumption_type = models.CharField(max_length=10, blank=True, null=True)
    consumption_rate_or_unit = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    accepted_gross = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    consumption_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    customer_due = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    manual_reason = models.TextField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "return_calculations"


class CustomerBalanceTransaction(TimeStampedModel):
    TYPE_CHOICES = [
        ("return_credit", "إضافة رصيد مرتجع"), ("purchase_use", "استخدام رصيد"),
        ("cash_refund", "استرداد نقدي"), ("adjustment", "تسوية"), ("reversal", "عكس حركة"),
    ]
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, db_column="customer_id")
    return_header = models.ForeignKey(ReturnHeader, on_delete=models.PROTECT, db_column="return_id", blank=True, null=True)
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    direction = models.SmallIntegerField()
    reference_no = models.CharField(max_length=60, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)

    class Meta:
        managed = False
        db_table = "customer_balance_transactions"


class CustomerCreditUsage(TimeStampedModel):
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, db_column="customer_id")
    balance_transaction = models.ForeignKey(CustomerBalanceTransaction, on_delete=models.PROTECT, db_column="balance_transaction_id")
    document_reference = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        managed = False
        db_table = "customer_credit_usages"


class CustomerRefund(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, db_column="customer_id")
    balance_transaction = models.ForeignKey(CustomerBalanceTransaction, on_delete=models.PROTECT, db_column="balance_transaction_id")
    refund_no = models.CharField(max_length=50, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_method = models.CharField(max_length=20)
    paid_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "customer_refunds"



class SupplierBalanceTransaction(TimeStampedModel):
    TYPE_CHOICES = [
        ("purchase_return_credit", "رصيد مرتجع مشتريات"),
        ("settlement_use", "تسوية مع المورد"), ("cash_refund", "استرداد نقدي"),
        ("adjustment", "تسوية"), ("reversal", "عكس حركة"),
    ]
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id")
    return_header = models.ForeignKey(ReturnHeader, on_delete=models.PROTECT, db_column="return_id", blank=True, null=True)
    transaction_type = models.CharField(max_length=24, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    direction = models.SmallIntegerField()
    reference_no = models.CharField(max_length=60, blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)

    class Meta:
        managed = False
        db_table = "supplier_balance_transactions"


class SupplierCreditSettlement(TimeStampedModel):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id")
    balance_transaction = models.ForeignKey(SupplierBalanceTransaction, on_delete=models.PROTECT, db_column="balance_transaction_id")
    document_reference = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        managed = False
        db_table = "supplier_credit_settlements"


class SupplierRefund(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id")
    balance_transaction = models.ForeignKey(SupplierBalanceTransaction, on_delete=models.PROTECT, db_column="balance_transaction_id")
    refund_no = models.CharField(max_length=50, unique=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    payment_method = models.CharField(max_length=20)
    paid_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "supplier_refunds"


class StockMovement(TimeStampedModel):
    TYPE_CHOICES = [
        ("purchase_receipt", "استلام مشتريات"), ("sales_issue", "صرف مبيعات"),
        ("sales_return", "مرتجع مبيعات"), ("purchase_return", "مرتجع مشتريات"),
        ("adjustment", "تسوية"), ("reversal", "عكس حركة"),
    ]
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, db_column="warehouse_id")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id")
    return_header = models.ForeignKey(ReturnHeader, on_delete=models.PROTECT, db_column="return_id", blank=True, null=True)
    movement_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    direction = models.SmallIntegerField()
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    reference_no = models.CharField(max_length=60, blank=True, null=True)
    idempotency_key = models.CharField(max_length=100, blank=True, null=True, unique=True)

    class Meta:
        managed = False
        db_table = "stock_movements"


class AuditLog(models.Model):
    entity_type = models.CharField(max_length=60)
    entity_id = models.BigIntegerField()
    action = models.CharField(max_length=40)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "audit_logs"
        indexes = [models.Index(fields=["entity_type", "entity_id", "created_at"], name="ix_audit_entity_history")]


class ItemSupplierLink(TimeStampedModel):
    item = models.ForeignKey(Item, on_delete=models.PROTECT, db_column="item_id", related_name="supplier_links")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id", related_name="item_links")
    is_active = models.BooleanField(default=True)
    is_preferred = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = "item_supplier_links"


class ReturnPieceDetail(TimeStampedModel):
    INSPECTION_CHOICES = [("pending", "قيد الفحص"), ("accepted", "مقبول"), ("rejected", "مرفوض")]
    return_line = models.ForeignKey(ReturnLine, on_delete=models.PROTECT, db_column="return_line_id", related_name="pieces")
    piece_code = models.CharField(max_length=50, unique=True)
    source_customer_piece = models.ForeignKey("self", on_delete=models.PROTECT, db_column="source_customer_piece_id", blank=True, null=True, related_name="supplier_return_pieces")
    original_invoice_line_id = models.BigIntegerField(blank=True, null=True)
    production_date = models.DateField(blank=True, null=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, db_column="supplier_id", blank=True, null=True)
    inspection_status = models.CharField(max_length=12, choices=INSPECTION_CHOICES, default="pending")
    rejection_reason = models.TextField(blank=True, null=True)
    consumption_date_basis = models.CharField(max_length=12, blank=True, null=True)
    elapsed_months = models.IntegerField(blank=True, null=True)
    consumption_type = models.CharField(max_length=10, blank=True, null=True)
    consumption_amount = models.DecimalField(max_digits=14, decimal_places=2, blank=True, null=True)
    consumption_rate_snapshot = models.DecimalField(max_digits=14, decimal_places=4, blank=True, null=True)
    manual_reason = models.TextField(blank=True, null=True)

    class Meta:
        managed = False
        db_table = "return_piece_details"


class HRDepartment(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_departments"
        ordering = ["name"]


class HRJobTitle(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_job_titles"
        ordering = ["name"]


class HREmployee(models.Model):
    STATUS_CHOICES = [
        ("active", "على رأس العمل"), ("on_leave", "إجازة"),
        ("suspended", "موقوف"), ("terminated", "منتهي الخدمة"),
    ]
    CONTRACT_CHOICES = [
        ("permanent", "دائم"), ("temporary", "مؤقت"),
        ("daily", "يومية"), ("other", "أخرى"),
    ]
    employee_no = models.CharField(max_length=30, unique=True)
    full_name = models.CharField(max_length=200)
    national_id = models.CharField(max_length=30, blank=True, null=True, unique=True)
    phone = models.CharField(max_length=40, blank=True, null=True)
    email = models.EmailField(max_length=254, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    hire_date = models.DateField()
    employment_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    department = models.ForeignKey(HRDepartment, on_delete=models.PROTECT, db_column="department_id", blank=True, null=True)
    job_title = models.ForeignKey(HRJobTitle, on_delete=models.PROTECT, db_column="job_title_id", blank=True, null=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, db_column="branch_id", blank=True, null=True)
    manager = models.ForeignKey("self", on_delete=models.PROTECT, db_column="manager_id", blank=True, null=True)
    contract_type = models.CharField(max_length=20, choices=CONTRACT_CHOICES, default="permanent")
    contract_start = models.DateField(blank=True, null=True)
    contract_end = models.DateField(blank=True, null=True)
    basic_salary = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_employees"
        ordering = ["employee_no"]


class HRWorkShift(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=160)
    start_time = models.TimeField()
    end_time = models.TimeField()
    ends_next_day = models.BooleanField(default=False)
    grace_minutes = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_work_shifts"
        ordering = ["name"]

    @property
    def duration_minutes(self):
        from datetime import datetime, timedelta
        start = datetime.combine(datetime.today(), self.start_time)
        end = datetime.combine(datetime.today(), self.end_time)
        if self.ends_next_day:
            end += timedelta(days=1)
        return int((end - start).total_seconds() // 60)


class HRAttendanceRecord(models.Model):
    STATUS_CHOICES = [
        ("present", "حاضر"), ("absent", "غائب"), ("leave", "إجازة"),
        ("holiday", "عطلة"), ("incomplete", "بصمة غير مكتملة"),
    ]
    SOURCE_CHOICES = [("manual", "يدوي"), ("import", "استيراد"), ("device", "جهاز")]
    employee = models.ForeignKey(HREmployee, on_delete=models.PROTECT, db_column="employee_id")
    shift = models.ForeignKey(HRWorkShift, on_delete=models.PROTECT, db_column="shift_id")
    work_date = models.DateField()
    check_in_at = models.DateTimeField(blank=True, null=True)
    check_out_at = models.DateTimeField(blank=True, null=True)
    attendance_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="present")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default="manual")
    notes = models.TextField(blank=True, null=True)
    reviewed_by_id = models.BigIntegerField(blank=True, null=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_attendance_records"
        constraints = [
            models.UniqueConstraint(fields=["employee", "shift", "work_date"], name="uq_hr_attendance_employee_shift_day"),
        ]


class HRPayrollPeriod(models.Model):
    STATUS_CHOICES = [("draft", "مسودة"), ("approved", "معتمدة"), ("posted", "مرحّلة"), ("cancelled", "ملغاة")]
    period_code = models.CharField(max_length=20, unique=True)
    period_start = models.DateField()
    period_end = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="draft")
    notes = models.TextField(blank=True, null=True)
    created_by_id = models.BigIntegerField(blank=True, null=True)
    approved_by_id = models.BigIntegerField(blank=True, null=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    posted_by_id = models.BigIntegerField(blank=True, null=True)
    posted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_payroll_periods"
        ordering = ["-period_start"]


class HRPayrollEntry(models.Model):
    PAYMENT_STATUS = [("unpaid", "غير مدفوع"), ("paid", "مدفوع"), ("partially_paid", "مدفوع جزئيًا"), ("cancelled", "ملغي")]
    period = models.ForeignKey(HRPayrollPeriod, on_delete=models.PROTECT, db_column="period_id", related_name="entries")
    employee = models.ForeignKey(HREmployee, on_delete=models.PROTECT, db_column="employee_id")
    base_salary = models.DecimalField(max_digits=14, decimal_places=2)
    allowances = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    bonuses = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    attendance_deduction = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    advance_deduction = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    penalty_deduction = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    other_deductions = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    net_salary = models.DecimalField(max_digits=14, decimal_places=2)
    payment_status = models.CharField(max_length=16, choices=PAYMENT_STATUS, default="unpaid")
    paid_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_payroll_entries"
        constraints = [models.UniqueConstraint(fields=["period", "employee"], name="uq_hr_payroll_period_employee")]


class HRAdvance(models.Model):
    STATUS_CHOICES = [("requested", "مطلوب"), ("approved", "معتمد"), ("paid", "مصروف"), ("rejected", "مرفوض"), ("closed", "مغلق")]
    employee = models.ForeignKey(HREmployee, on_delete=models.PROTECT, db_column="employee_id")
    request_date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.TextField()
    installments = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="requested")
    approved_by_id = models.BigIntegerField(blank=True, null=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    paid_by_id = models.BigIntegerField(blank=True, null=True)
    paid_at = models.DateTimeField(blank=True, null=True)
    repaid_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_advances"
        ordering = ["-request_date", "-id"]


class HRPenalty(models.Model):
    TYPE_CHOICES = [("warning", "إنذار"), ("deduction", "خصم"), ("suspension", "إيقاف"), ("other", "أخرى")]
    STATUS_CHOICES = [("pending", "قيد المراجعة"), ("approved", "معتمدة"), ("rejected", "مرفوضة"), ("applied", "مطبقة"), ("cancelled", "ملغاة")]
    employee = models.ForeignKey(HREmployee, on_delete=models.PROTECT, db_column="employee_id")
    penalty_date = models.DateField()
    penalty_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    reason = models.TextField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    approved_by_id = models.BigIntegerField(blank=True, null=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    applied_period = models.ForeignKey(HRPayrollPeriod, on_delete=models.PROTECT, db_column="applied_period_id", blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_penalties"
        ordering = ["-penalty_date", "-id"]


class HRLeaveRequest(models.Model):
    TYPE_CHOICES = [("annual", "سنوية"), ("sick", "مرضية"), ("unpaid", "بدون أجر"), ("emergency", "عارضة"), ("other", "أخرى")]
    STATUS_CHOICES = [("requested", "مطلوبة"), ("approved", "معتمدة"), ("rejected", "مرفوضة"), ("cancelled", "ملغاة")]
    employee = models.ForeignKey(HREmployee, on_delete=models.PROTECT, db_column="employee_id")
    leave_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    start_date = models.DateField()
    end_date = models.DateField()
    paid = models.BooleanField(default=True)
    reason = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="requested")
    approved_by_id = models.BigIntegerField(blank=True, null=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    notes = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = False
        db_table = "hr_leave_requests"
        ordering = ["-start_date", "-id"]


class HRAuditEvent(models.Model):
    actor_user_id = models.BigIntegerField(blank=True, null=True)
    entity_type = models.CharField(max_length=40)
    entity_id = models.BigIntegerField()
    action = models.CharField(max_length=40)
    before_data = models.JSONField(blank=True, null=True)
    after_data = models.JSONField(blank=True, null=True)
    reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "hr_audit_events"
        ordering = ["-created_at", "-id"]
