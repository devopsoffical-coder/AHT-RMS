from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import connection

from ..models import PurchaseInvoice, PurchaseInvoiceLine, SalesInvoice, SalesInvoiceLine

MONEY = Decimal("0.01")
ZERO = Decimal("0")


def _number(value, label):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"قيمة {label} غير صحيحة.")
    if not result.is_finite():
        raise ValidationError(f"قيمة {label} غير صحيحة.")
    return result


def _stock_balance(warehouse_id, item_id):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COALESCE(SUM(quantity * direction), 0)
            FROM stock_movements
            WHERE warehouse_id = %s AND item_id = %s
            """,
            [warehouse_id, item_id],
        )
        return Decimal(cursor.fetchone()[0])


def _settled_amount(invoice_type, invoice_id):
    invoice_column = "sales_invoice_id" if invoice_type == "sales" else "purchase_invoice_id"
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
              COALESCE((
                SELECT SUM(a.amount)
                FROM party_settlement_allocations a
                JOIN party_settlements s ON s.id = a.settlement_id
                WHERE a.{invoice_column} = %s AND s.status = 'posted'
              ), 0)
              +
              COALESCE((
                SELECT SUM(e.goods_amount)
                FROM invoice_exchange_settlements e
                WHERE e.{invoice_column} = %s AND e.status = 'posted'
              ), 0)
            """,
            [invoice_id, invoice_id],
        )
        return Decimal(cursor.fetchone()[0]).quantize(MONEY, rounding=ROUND_HALF_UP)


def preview_posted_invoice_correction(*, invoice_type, invoice_id, lines, reason):
    """
    Read-only preview. Posted invoice rows and ledgers are never mutated here.
    Corrections are restricted to quantity/price edits on the original line set.
    """
    if invoice_type not in ("sales", "purchase"):
        raise ValidationError("نوع الفاتورة غير صحيح.")
    if not isinstance(lines, list) or not lines:
        raise ValidationError("أرسل تفاصيل الأصناف كاملة لمعاينة التصحيح.")
    reason = str(reason or "").strip()
    if len(reason) < 5 or len(reason) > 500:
        raise ValidationError("سبب التصحيح مطلوب (من 5 إلى 500 حرف).")

    invoice_model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
    line_model = SalesInvoiceLine if invoice_type == "sales" else PurchaseInvoiceLine
    price_field = "unit_price" if invoice_type == "sales" else "unit_cost"
    invoice = invoice_model.objects.select_related("warehouse").filter(pk=invoice_id).first()
    if invoice is None:
        raise ValidationError("الفاتورة غير موجودة.")
    if invoice.status != "posted":
        raise ValidationError("معاينة التصحيح متاحة للفواتير المرحلة فقط.")
    if not invoice.warehouse_id:
        raise ValidationError("الفاتورة لا تحتوي على مخزن محدد.")

    original = list(line_model.objects.filter(invoice=invoice).select_related("item").order_by("pk"))
    if not original:
        raise ValidationError("الفاتورة لا تحتوي على أصناف.")
    # Use the latest immutable correction snapshot as the effective baseline.
    # Original posted invoice rows remain unchanged.
    invoice_column = "sales_invoice_id" if invoice_type == "sales" else "purchase_invoice_id"
    line_column = "sales_line_id" if invoice_type == "sales" else "purchase_line_id"
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id FROM invoice_corrections WHERE {invoice_column} = %s ORDER BY id DESC LIMIT 1",
            [invoice.pk],
        )
        latest = cursor.fetchone()
        effective = {}
        if latest:
            cursor.execute(
                f"SELECT {line_column}, new_quantity, new_unit_price FROM invoice_correction_lines WHERE correction_id = %s",
                [latest[0]],
            )
            effective = {row[0]: (Decimal(row[1]), Decimal(row[2])) for row in cursor.fetchall()}
    by_id = {line.pk: line for line in original}
    prepared = {}
    for entry in lines:
        if not isinstance(entry, dict):
            raise ValidationError("بيانات أحد الأصناف غير صحيحة.")
        raw_id = entry.get("line_id")
        try:
            line_id_decimal = Decimal(str(raw_id))
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("معرف سطر الفاتورة غير صحيح.")
        if not line_id_decimal.is_finite() or line_id_decimal <= 0 or line_id_decimal != line_id_decimal.to_integral_value():
            raise ValidationError("معرف سطر الفاتورة غير صحيح.")
        line_id = int(line_id_decimal)
        if line_id not in by_id or line_id in prepared:
            raise ValidationError("يوجد سطر غير تابع للفاتورة أو سطر مكرر.")
        quantity = _number(entry.get("quantity"), "الكمية")
        price = _number(entry.get(price_field), "سعر الوحدة")
        if quantity <= ZERO or price < ZERO:
            raise ValidationError("الكمية يجب أن تكون أكبر من صفر والسعر لا يقل عن صفر.")
        # Match the posted invoice line column precision before computing a preview.
        # Reject silent rounding so preview and any future posting use identical values.
        if quantity >= Decimal("100000000000") or price >= Decimal("1000000000000"):
            raise ValidationError("الكمية أو السعر يتجاوز الحد المسموح به.")
        try:
            valid_precision = quantity == quantity.quantize(Decimal("0.001")) and price == price.quantize(MONEY)
        except InvalidOperation:
            valid_precision = False
        if not valid_precision:
            raise ValidationError("الكمية تقبل 3 منازل عشرية والسعر منزلتين عشريتين فقط.")
        prepared[line_id] = (quantity, price)

    if set(prepared) != set(by_id):
        raise ValidationError("يجب إرسال جميع أسطر الفاتورة الأصلية؛ لا يمكن إضافة أو حذف أصناف في هذه المرحلة.")

    old_total = ZERO
    new_total = ZERO
    result_lines = []
    inventory_checks = {}
    for line in original:
        new_quantity, new_price = prepared[line.pk]
        old_quantity, old_price = effective.get(line.pk, (Decimal(line.quantity), Decimal(getattr(line, price_field))))
        old_line_total = (old_quantity * old_price).quantize(MONEY, rounding=ROUND_HALF_UP)
        new_line_total = (new_quantity * new_price).quantize(MONEY, rounding=ROUND_HALF_UP)
        quantity_delta = new_quantity - old_quantity
        old_total += old_quantity * old_price
        new_total += new_quantity * new_price

        # Sales quantity increases issue more stock; purchase quantity decreases issue stock.
        stock_out = quantity_delta if invoice_type == "sales" else -quantity_delta
        # Invoice creation forbids duplicate items. Keep one stock delta
        # per item and reject legacy invalid invoices rather than masking them.
        key = line.item_id
        if key in inventory_checks:
            raise ValidationError("لا يمكن تصحيح فاتورة تحتوي على صنف مكرر.")
        inventory_checks[key] = stock_out

        result_lines.append({
            "line_id": line.pk,
            "item_id": line.item_id,
            "item_code": line.item.code,
            "item_name": line.item.name,
            "old_quantity": str(old_quantity),
            "new_quantity": str(new_quantity),
            "quantity_delta": str(quantity_delta),
            "old_unit_price": str(old_price),
            "new_unit_price": str(new_price),
            "old_line_total": str(old_line_total),
            "new_line_total": str(new_line_total),
            "line_total_delta": str(new_line_total - old_line_total),
        })

    old_total = old_total.quantize(MONEY, rounding=ROUND_HALF_UP)
    new_total = new_total.quantize(MONEY, rounding=ROUND_HALF_UP)
    settled = _settled_amount(invoice_type, invoice.pk)
    inventory = []
    blocked = []
    for item_id, required in inventory_checks.items():
        if required <= ZERO:
            continue
        balance = _stock_balance(invoice.warehouse_id, item_id)
        row = next(line for line in original if line.item_id == item_id)
        inventory.append({
            "item_id": item_id,
            "item_code": row.item.code,
            "required_issue_quantity": str(required),
            "available_quantity": str(balance),
            "sufficient": balance >= required,
        })
        if balance < required:
            blocked.append(row.item.name)

    return {
        "invoice_type": invoice_type,
        "invoice_id": invoice.pk,
        "correction_version": latest[0] if latest else None,
        "invoice_no": invoice.invoice_no,
        "status": invoice.status,
        "reason": reason,
        "old_total": str(old_total),
        "new_total": str(new_total),
        "total_delta": str(new_total - old_total),
        "already_settled": str(settled),
        "new_outstanding": str(max(new_total - settled, ZERO).quantize(MONEY)),
        "excess_settlement_credit": str(max(settled - new_total, ZERO).quantize(MONEY)),
        "inventory_checks": inventory,
        "inventory_feasible": not blocked,
        "blocking_reasons": ([f"الرصيد غير كافٍ للأصناف: {', '.join(blocked)}"] if blocked else []),
        "lines": result_lines,
        "has_changes": any(
            Decimal(line["quantity_delta"]) != ZERO
            or Decimal(line["new_unit_price"]) != Decimal(line["old_unit_price"])
            for line in result_lines
        ),
        "preview_only": True,
    }
