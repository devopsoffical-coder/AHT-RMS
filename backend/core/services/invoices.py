from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from ..models import (
    AuditLog,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    SalesInvoice,
    SalesInvoiceLine,
    StockMovement,
    Warehouse,
)

FOUR_PLACES = Decimal("0.0001")
ZERO = Decimal("0")


def _average_stock_cost(*, warehouse_id: int, item_id: int):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              COALESCE(SUM(quantity * direction), 0),
              COALESCE(SUM(quantity * direction * unit_cost), 0)
            FROM stock_movements
            WHERE warehouse_id = %s AND item_id = %s
            """,
            [warehouse_id, item_id],
        )
        quantity, value = cursor.fetchone()
    quantity = Decimal(quantity)
    value = Decimal(value)
    if quantity <= ZERO:
        return quantity, None
    average = (value / quantity).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
    if average < ZERO:
        raise ValidationError("متوسط تكلفة المخزون الناتج غير صحيح؛ راجع حركات الصنف.")
    return quantity, average


@transaction.atomic
def post_invoice(*, invoice_type: str, invoice_id: int, idempotency_key: str):
    if invoice_type not in ("sales", "purchase"):
        raise ValidationError("نوع الفاتورة غير صحيح.")
    if (not isinstance(idempotency_key, str) or not idempotency_key.strip()
            or idempotency_key != idempotency_key.strip() or len(idempotency_key) > 80):
        raise ValidationError("مفتاح منع التكرار مطلوب وبحد أقصى 80 حرفًا.")

    model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
    line_model = SalesInvoiceLine if invoice_type == "sales" else PurchaseInvoiceLine
    movement_type = "sales_issue" if invoice_type == "sales" else "purchase_receipt"
    direction = -1 if invoice_type == "sales" else 1
    stored_key = f"{invoice_type}:{idempotency_key}"

    invoice = model.objects.select_for_update().get(pk=invoice_id)
    if invoice.status == "posted":
        if invoice.idempotency_key == stored_key:
            return invoice
        raise ValidationError("الفاتورة مرحّلة بالفعل بمفتاح تنفيذ مختلف.")
    if invoice.status != "draft":
        raise ValidationError("لا يمكن ترحيل فاتورة ملغاة أو غير مسودة.")
    if not invoice.warehouse_id:
        raise ValidationError("حدد مخزن الفاتورة قبل الترحيل.")

    warehouse = Warehouse.objects.select_for_update().get(pk=invoice.warehouse_id)
    if not warehouse.is_active or warehouse.branch_id != invoice.branch_id:
        raise ValidationError("مخزن الفاتورة غير نشط أو لا يتبع الفرع المحدد.")

    lines = list(
        line_model.objects.select_for_update()
        .filter(invoice=invoice)
        .select_related("item")
        .order_by("pk")
    )
    if not lines:
        raise ValidationError("لا يمكن ترحيل فاتورة بدون أصناف.")

    if model.objects.filter(idempotency_key=stored_key).exclude(pk=invoice.pk).exists():
        raise ValidationError("مفتاح منع التكرار مستخدم في فاتورة أخرى.")

    # The party ledger must use the same amount as the persisted invoice lines.
    # Round only after summing, matching invoice creation's database monetary precision.
    line_total = ZERO
    for line in lines:
        quantity = Decimal(line.quantity)
        price = Decimal(line.unit_price if invoice_type == "sales" else line.unit_cost)
        if not quantity.is_finite() or quantity <= ZERO or not price.is_finite() or price < ZERO:
            raise ValidationError("كمية أو سعر الصنف غير صالح.")
        line_total += quantity * price
    if line_total >= Decimal("999999999999.995"):
        raise ValidationError("إجمالي الفاتورة يتجاوز الحد المسموح.")
    line_total = line_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not invoice.total_amount.is_finite() or invoice.total_amount != line_total:
        raise ValidationError("إجمالي الفاتورة لا يطابق مجموع أسعار وكميات الأصناف؛ راجع الفاتورة قبل الترحيل.")

    # Validate aggregate demand against the opening stock before inserting any movement.
    # Per-line balances below then reflect movements already written in this transaction.
    if invoice_type == "sales":
        requested_by_item = {}
        for line in lines:
            quantity = Decimal(line.quantity)
            if not quantity.is_finite() or quantity <= ZERO:
                raise ValidationError("كمية الصنف يجب أن تكون أكبر من صفر.")
            requested_by_item[line.item_id] = requested_by_item.get(line.item_id, ZERO) + quantity
        for item_id, requested in requested_by_item.items():
            on_hand, _ = _average_stock_cost(warehouse_id=warehouse.pk, item_id=item_id)
            if on_hand < requested:
                raise ValidationError(f"الرصيد غير كافٍ للصنف؛ المتاح {on_hand} والمطلوب {requested}.")

    for line in lines:
        quantity = Decimal(line.quantity)
        if not quantity.is_finite() or quantity <= ZERO:
            raise ValidationError("كمية الصنف يجب أن تكون أكبر من صفر.")
        if invoice_type == "purchase":
            unit_cost = Decimal(line.unit_cost)
            if not unit_cost.is_finite() or unit_cost < ZERO:
                raise ValidationError("تكلفة الشراء يجب أن تكون رقمًا صالحًا غير سالب.")
            unit_cost = unit_cost.quantize(FOUR_PLACES)
        else:
            on_hand, unit_cost = _average_stock_cost(
                warehouse_id=warehouse.pk, item_id=line.item_id
            )
            if on_hand < quantity:
                raise ValidationError(
                    f"الرصيد غير كافٍ للصنف {line.item.code} - {line.item.name}. "
                    f"المتاح {on_hand} والمطلوب {quantity}."
                )
            if unit_cost is None:
                raise ValidationError(f"لا توجد تكلفة مخزون صالحة للصنف {line.item.name}.")

            line.original_unit_cost = unit_cost
            line.save(update_fields=["original_unit_cost"])

        StockMovement.objects.create(
            warehouse=warehouse,
            item=line.item,
            movement_type=movement_type,
            quantity=quantity,
            direction=direction,
            unit_cost=unit_cost,
            reference_no=invoice.invoice_no,
            idempotency_key=f"invoice:{invoice_type}:{invoice.pk}:line:{line.pk}:stock",
        )

    invoice.status = "posted"
    invoice.idempotency_key = stored_key
    invoice.posted_at = timezone.now()
    invoice.save(update_fields=["status", "idempotency_key", "posted_at"])

    # Post the invoice amount to the party subledger in the same transaction
    # as stock movements and invoice status. Debit increases customer receivable;
    # credit increases supplier payable.
    with connection.cursor() as cursor:
        if invoice_type == "sales":
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type, customer_id, supplier_id, sales_invoice_id,
                   purchase_invoice_id, transaction_type, debit, credit,
                   reference_no, idempotency_key)
                VALUES ('customer', %s, NULL, %s, NULL, 'sales_invoice',
                        %s, 0, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                [invoice.customer_id, invoice.pk, invoice.total_amount,
                 invoice.invoice_no, f"invoice-party:sales:{invoice.pk}"],
            )
        else:
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type, customer_id, supplier_id, sales_invoice_id,
                   purchase_invoice_id, transaction_type, debit, credit,
                   reference_no, idempotency_key)
                VALUES ('supplier', NULL, %s, NULL, %s, 'purchase_invoice',
                        0, %s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                [invoice.supplier_id, invoice.pk, invoice.total_amount,
                 invoice.invoice_no, f"invoice-party:purchase:{invoice.pk}"],
            )

    AuditLog.objects.create(
        entity_type=f"{invoice_type}_invoice",
        entity_id=invoice.pk,
        action="posted",
        details={
            "invoice_no": invoice.invoice_no,
            "warehouse_id": warehouse.pk,
            "line_count": len(lines),
            "stock_movement_type": movement_type,
        },
    )
    return invoice
