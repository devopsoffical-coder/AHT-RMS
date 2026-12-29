import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import connection, transaction

from ..models import AuditLog, Item, PurchaseInvoice, PurchaseInvoiceLine, SalesInvoice, SalesInvoiceLine, StockMovement, Warehouse
from .invoices import _average_stock_cost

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
        "posting_blocking_reasons": (
            ([f"الرصيد غير كافٍ للأصناف: {', '.join(blocked)}"] if blocked else [])
            + ([
                reason
                for line in result_lines
                if invoice_type == "purchase"
                and line["old_unit_price"] != line["new_unit_price"]
                for reason in [_purchase_cost_revaluation_block_reason(
                    invoice_id=invoice.pk, line_id=line["line_id"],
                    warehouse_id=invoice.warehouse_id, item_id=line["item_id"],
                    quantity=line["old_quantity"],
                ) or (
                    "يجب فصل تعديل تكلفة الشراء عن تعديل الكمية في نفس عملية التصحيح."
                    if Decimal(line["quantity_delta"]) != ZERO else None
                )]
                if reason
            ])
        ),
        "posting_supported": not blocked and not (
            invoice_type == "purchase" and any(
                line["old_unit_price"] != line["new_unit_price"]
                and (
                    _purchase_cost_revaluation_block_reason(
                        invoice_id=invoice.pk, line_id=line["line_id"],
                        warehouse_id=invoice.warehouse_id, item_id=line["item_id"],
                        quantity=line["old_quantity"],
                    ) is not None
                    or Decimal(line["quantity_delta"]) != ZERO
                )
                for line in result_lines
            )
        ),
        "lines": result_lines,
        "has_changes": any(
            Decimal(line["quantity_delta"]) != ZERO
            or Decimal(line["new_unit_price"]) != Decimal(line["old_unit_price"])
            for line in result_lines
        ),
        "preview_only": True,
    }



def _purchase_cost_revaluation_block_reason(*, invoice_id, line_id, warehouse_id, item_id, quantity):
    """Allow cost-only revaluation only while the corrected receipt remains untouched."""
    original_key = f"invoice:purchase:{invoice_id}:line:{line_id}:stock"
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT id FROM stock_movements
               WHERE idempotency_key = %s AND warehouse_id = %s AND item_id = %s""",
            [original_key, warehouse_id, item_id],
        )
        receipt = cursor.fetchone()
        if not receipt:
            return "لا توجد حركة استلام أصلية موثوقة لسطر فاتورة الشراء."
        cursor.execute(
            """SELECT EXISTS(
                 SELECT 1 FROM stock_movements m
                 WHERE m.warehouse_id = %s AND m.item_id = %s AND m.id > %s
                   AND NOT EXISTS (
                     SELECT 1
                     FROM invoice_correction_lines l
                     JOIN invoice_corrections c ON c.id = l.correction_id
                     WHERE c.purchase_invoice_id = %s AND l.purchase_line_id = %s
                       AND m.idempotency_key IN (
                         'invoice-correction:' || c.id::text || ':line:' || l.purchase_line_id::text || ':revalue-in',
                         'invoice-correction:' || c.id::text || ':line:' || l.purchase_line_id::text || ':revalue-out'
                       )
                   )
               )""",
            [warehouse_id, item_id, receipt[0], invoice_id, line_id],
        )
        has_later_movement = cursor.fetchone()[0]
    if has_later_movement:
        return "لا يمكن إعادة تقييم تكلفة الشراء بعد وجود حركات لاحقة للصنف؛ يلزم إعادة احتساب تسلسل المخزون وتكلفة المبيعات."
    on_hand = _stock_balance(warehouse_id, item_id)
    if on_hand < Decimal(quantity):
        return "الرصيد الحالي لا يكفي لإثبات بقاء كامل كمية فاتورة الشراء دون استهلاك."
    return None


def _sales_correction_return_cost(*, invoice_id, line_id, expected_quantity):
    """Average cost of the net quantity actually issued for this invoice line."""
    line = SalesInvoiceLine.objects.get(pk=line_id, invoice_id=invoice_id)
    if line.original_unit_cost is None:
        raise ValidationError("لا توجد تكلفة أصلية مسجلة لسطر فاتورة البيع.")
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT COALESCE(SUM(m.quantity * m.direction), 0),
                      COALESCE(SUM(m.quantity * m.direction * m.unit_cost), 0)
               FROM invoice_correction_lines l
               JOIN invoice_corrections c ON c.id = l.correction_id
               JOIN stock_movements m ON m.idempotency_key =
                   'invoice-correction:' || c.id::text || ':line:' || l.sales_line_id::text
               WHERE c.sales_invoice_id = %s AND l.sales_line_id = %s""",
            [invoice_id, line_id],
        )
        quantity_delta, value_delta = cursor.fetchone()
    net_quantity = Decimal(line.quantity) - Decimal(quantity_delta)
    net_value = Decimal(line.quantity) * Decimal(line.original_unit_cost) - Decimal(value_delta)
    # A missing or inconsistent prior stock adjustment must never silently
    # become a new inventory valuation. The effective line snapshot is the
    # independent quantity baseline, including price-only corrections.
    if net_quantity != Decimal(expected_quantity) or net_quantity <= ZERO or net_value < ZERO:
        raise ValidationError("تعذر مطابقة تكلفة حركات المخزون السابقة مع كمية سطر فاتورة البيع.")
    if not net_value.is_finite():
        raise ValidationError("قيمة تكلفة المخزون غير صالحة.")

    return (net_value / net_quantity).quantize(Decimal("0.0001"))


@transaction.atomic
def post_invoice_correction(*, invoice_type, invoice_id, lines, reason,
                            idempotency_key, expected_version):
    """Post an immutable correction and its stock/party adjustments atomically.

    Purchase cost-only revaluation is limited to untouched receipt stock.
    Cash settlements are not altered.
    """
    if invoice_type not in ("sales", "purchase"):
        raise ValidationError("نوع الفاتورة غير صحيح.")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise ValidationError("مفتاح منع التكرار مطلوب وبحد أقصى 128 حرفًا.")
    key = idempotency_key.strip()
    if expected_version is not None and (isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version <= 0):
        raise ValidationError("إصدار التصحيح غير صحيح.")
    fingerprint = hashlib.sha256(json.dumps(
        {"invoice_type": invoice_type, "invoice_id": invoice_id, "lines": lines,
         "reason": reason, "expected_version": expected_version},
        sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"),
    ).encode()).hexdigest()
    model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
    invoice = model.objects.select_for_update().filter(pk=invoice_id).first()
    if invoice is None:
        raise ValidationError("الفاتورة غير موجودة.")
    # Serialize retries even when the same key is used against different invoices.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])
        cursor.execute(
            "SELECT id, payload_fingerprint FROM invoice_corrections WHERE idempotency_key=%s",
            [key],
        )
        previous = cursor.fetchone()
    if previous:
        if previous[1] != fingerprint:
            raise ValidationError("مفتاح منع التكرار مستخدم ببيانات مختلفة.")
        return {"correction_id": previous[0], "idempotent": True}
    preview = preview_posted_invoice_correction(
        invoice_type=invoice_type, invoice_id=invoice_id, lines=lines, reason=reason,
    )
    if preview["correction_version"] != expected_version:
        raise ValidationError("تغيرت الفاتورة بعد المعاينة؛ أعد المعاينة قبل الاعتماد.")
    if not preview["has_changes"]:
        raise ValidationError("لا توجد تغييرات لاعتمادها.")
    if not preview["inventory_feasible"]:
        raise ValidationError(preview["blocking_reasons"])
    if invoice_type == "purchase" and preview["posting_blocking_reasons"]:
        raise ValidationError(preview["posting_blocking_reasons"])
    warehouse = Warehouse.objects.select_for_update().get(pk=invoice.warehouse_id)
    if not warehouse.is_active or warehouse.branch_id != invoice.branch_id:
        raise ValidationError("مخزن الفاتورة غير نشط أو لا يتبع الفرع.")

    # Stock may have changed while this transaction waited for the warehouse
    # lock. Rebuild the preview under the same lock used by invoice posting so
    # a cost-only revaluation cannot slip through after a concurrent stock issue.
    locked_preview = preview_posted_invoice_correction(
        invoice_type=invoice_type, invoice_id=invoice_id, lines=lines, reason=reason,
    )
    if locked_preview["correction_version"] != expected_version:
        raise ValidationError("تغيرت الفاتورة بعد المعاينة؛ أعد المعاينة قبل الاعتماد.")
    if not locked_preview["has_changes"]:
        raise ValidationError("لا توجد تغييرات لاعتمادها.")
    if not locked_preview["inventory_feasible"]:
        raise ValidationError(locked_preview["blocking_reasons"])
    if invoice_type == "purchase" and locked_preview["posting_blocking_reasons"]:
        raise ValidationError(locked_preview["posting_blocking_reasons"])
    preview = locked_preview

    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO invoice_corrections
               (sales_invoice_id,purchase_invoice_id,idempotency_key,payload_fingerprint,
                reason,old_total,new_total)
               VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            [invoice.pk if invoice_type == "sales" else None,
             invoice.pk if invoice_type == "purchase" else None,
             key, fingerprint, preview["reason"], preview["old_total"], preview["new_total"]],
        )
        correction_id = cursor.fetchone()[0]
    line_column = "sales_line_id" if invoice_type == "sales" else "purchase_line_id"
    for row in sorted(preview["lines"], key=lambda entry: entry["item_id"]):
        delta = Decimal(row["quantity_delta"])
        if invoice_type == "purchase" and row["old_unit_price"] != row["new_unit_price"]:
            if delta != ZERO:
                raise ValidationError("يجب فصل تعديل تكلفة الشراء عن تعديل الكمية.")
            old_cost = Decimal(row["old_unit_price"])
            new_cost = Decimal(row["new_unit_price"])
            quantity = Decimal(row["old_quantity"])
            # A zero-net-quantity pair changes inventory value without rewriting
            # the immutable receipt or changing the physical stock balance.
            StockMovement.objects.create(
                warehouse=warehouse, item_id=row["item_id"], movement_type="adjustment",
                quantity=quantity, direction=1, unit_cost=new_cost,
                reference_no=invoice.invoice_no,
                idempotency_key=f"invoice-correction:{correction_id}:line:{row['line_id']}:revalue-in",
            )
            StockMovement.objects.create(
                warehouse=warehouse, item_id=row["item_id"], movement_type="adjustment",
                quantity=quantity, direction=-1, unit_cost=old_cost,
                reference_no=invoice.invoice_no,
                idempotency_key=f"invoice-correction:{correction_id}:line:{row['line_id']}:revalue-out",
            )
        if delta:
            # Lock the item as well as warehouse before checking weighted average.
            item = Item.objects.select_for_update().get(pk=row["item_id"])
            direction = (-1 if delta > ZERO else 1) if invoice_type == "sales" else (1 if delta > ZERO else -1)
            quantity = abs(delta)
            on_hand, average = _average_stock_cost(warehouse_id=warehouse.pk, item_id=item.pk)
            if direction < 0 and (on_hand < quantity or average is None):
                raise ValidationError(f"الرصيد غير كافٍ للصنف {item.code}.")
            # Returning a corrected sale reverses the cost of this invoice's
            # net issues, not the unrelated current cost of other stock receipts.
            if invoice_type == "sales" and direction > 0:
                cost = _sales_correction_return_cost(
                    invoice_id=invoice.pk, line_id=row["line_id"],
                    expected_quantity=row["old_quantity"],
                )
            elif direction < 0:
                cost = average
            else:
                cost = Decimal(row["new_unit_price"])
            if cost is None:
                raise ValidationError("لا توجد تكلفة مخزون صالحة للصنف.")
            StockMovement.objects.create(
                warehouse=warehouse, item=item, movement_type="adjustment",
                quantity=quantity, direction=direction, unit_cost=cost,
                reference_no=invoice.invoice_no,
                idempotency_key=f"invoice-correction:{correction_id}:line:{row['line_id']}",
            )
        with connection.cursor() as cursor:
            cursor.execute(
                f"""INSERT INTO invoice_correction_lines
                    (correction_id,{line_column},old_quantity,new_quantity,old_unit_price,new_unit_price)
                    VALUES (%s,%s,%s,%s,%s,%s)""",
                [correction_id, row["line_id"], row["old_quantity"], row["new_quantity"],
                 row["old_unit_price"], row["new_unit_price"]],
            )
    delta = Decimal(preview["total_delta"])
    if delta:
        debit = max(delta, ZERO) if invoice_type == "sales" else max(-delta, ZERO)
        credit = max(-delta, ZERO) if invoice_type == "sales" else max(delta, ZERO)
        with connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO invoice_party_ledger
                   (party_type,customer_id,supplier_id,sales_invoice_id,purchase_invoice_id,
                    transaction_type,debit,credit,reference_no,idempotency_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                ["customer" if invoice_type == "sales" else "supplier",
                 invoice.customer_id if invoice_type == "sales" else None,
                 invoice.supplier_id if invoice_type == "purchase" else None,
                 None, None, "adjustment",
                 debit, credit, invoice.invoice_no, f"invoice-correction-party:{correction_id}"],
            )
    AuditLog.objects.create(
        entity_type=f"{invoice_type}_invoice", entity_id=invoice.pk,
        action="corrected", details={"correction_id": correction_id,
                                     "old_total": preview["old_total"],
                                     "new_total": preview["new_total"]},
    )
    return {"correction_id": correction_id, "idempotent": False}
