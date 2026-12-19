from django.contrib import admin
from .models import (
    AuditLog, Branch, Customer, CustomerBalanceTransaction, CustomerCreditUsage,
    CustomerRefund, Item, ItemCategory, ItemConsumptionRule, ItemConsumptionTier,
    PurchaseInvoice, PurchaseInvoiceLine, ReturnCalculation, ReturnHeader, ReturnLine,
    SalesInvoice, SalesInvoiceLine, StockMovement, Supplier, Unit, Warehouse,
)


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active")
    search_fields = ("code", "name")
    list_filter = ("is_active",)


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "branch", "is_active")
    search_fields = ("code", "name", "branch__name")
    list_filter = ("branch", "is_active")


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "opening_balance", "is_active")
    search_fields = ("code", "name", "phone")
    list_filter = ("is_active",)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "phone", "is_active")
    search_fields = ("code", "name", "phone")
    list_filter = ("is_active",)


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "category", "unit", "is_active", "track_lot")
    search_fields = ("code", "name", "barcode")
    list_filter = ("category", "is_active", "track_lot")


@admin.register(ItemConsumptionRule)
class ItemConsumptionRuleAdmin(admin.ModelAdmin):
    list_display = ("item", "effective_from", "effective_to", "is_active")
    list_filter = ("is_active",)


@admin.register(ItemConsumptionTier)
class ItemConsumptionTierAdmin(admin.ModelAdmin):
    list_display = ("rule", "month_number", "value_type", "value")
    list_filter = ("value_type", "month_number")


@admin.register(ReturnHeader)
class ReturnHeaderAdmin(admin.ModelAdmin):
    list_display = ("return_no", "return_type", "request_date", "status", "branch")
    search_fields = ("return_no",)
    list_filter = ("return_type", "status", "branch")
    readonly_fields = ("posted_at",)


@admin.register(ReturnLine)
class ReturnLineAdmin(admin.ModelAdmin):
    list_display = ("return_header", "item", "requested_quantity", "accepted_quantity", "rejected_quantity")
    search_fields = ("return_header__return_no", "item__code", "item__name")


@admin.register(ReturnCalculation)
class ReturnCalculationAdmin(admin.ModelAdmin):
    list_display = ("return_line", "elapsed_months", "applied_tier", "accepted_gross", "consumption_amount", "customer_due")
    readonly_fields = tuple(field.name for field in ReturnCalculation._meta.fields)


@admin.register(CustomerBalanceTransaction)
class CustomerBalanceTransactionAdmin(admin.ModelAdmin):
    list_display = ("customer", "transaction_type", "amount", "direction", "created_at")
    list_filter = ("transaction_type", "direction")
    readonly_fields = tuple(field.name for field in CustomerBalanceTransaction._meta.fields)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("warehouse", "item", "movement_type", "quantity", "direction", "created_at")
    list_filter = ("movement_type", "warehouse")
    readonly_fields = tuple(field.name for field in StockMovement._meta.fields)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("entity_type", "entity_id", "action", "created_at")
    list_filter = ("entity_type", "action")
    readonly_fields = tuple(field.name for field in AuditLog._meta.fields)


admin.site.register(ItemCategory)
admin.site.register(Unit)
admin.site.register(SalesInvoice)
admin.site.register(SalesInvoiceLine)
admin.site.register(PurchaseInvoice)
admin.site.register(PurchaseInvoiceLine)
admin.site.register(CustomerCreditUsage)
admin.site.register(CustomerRefund)
