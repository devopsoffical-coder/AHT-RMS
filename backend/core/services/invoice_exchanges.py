from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ..models import AuditLog, Item, PurchaseInvoice, SalesInvoice, StockMovement, Warehouse
from .invoices import _average_stock_cost

CENT = Decimal("0.01")
FOUR = Decimal("0.0001")
ZERO = Decimal("0.00")


def _decimal(value, label):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"قيمة {label} غير صحيحة.")
    if not number.is_finite():
        raise ValidationError(f"قيمة {label} غير صحيحة.")
    return number


def _identifier(value, label):
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"معرف {label} غير صحيح.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"معرف {label} غير صحيح.")
    if not number.is_finite() or number <= 0 or number != number.to_integral_value():
        raise ValidationError(f"معرف {label} غير صحيح.")
    return int(number)


def _next_number(sequence_key, prefix):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO document_number_sequences (sequence_key, prefix, next_value)
            VALUES (%s, %s, 2)
            ON CONFLICT (sequence_key) DO UPDATE
              SET next_value = document_number_sequences.next_value + 1
            RETURNING prefix, next_value - 1
            """,
            [sequence_key, prefix],
        )
        stored_prefix, number = cursor.fetchone()
    return f"{stored_prefix}-{number:06d}"


def _exchange_data(exchange_id):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, voucher_no, invoice_type, sales_invoice_id, purchase_invoice_id,
                   customer_id, supplier_id, cash_amount, goods_amount, total_amount,
                   cash_settlement_id, status
            FROM invoice_exchange_settlements WHERE id=%s
            """,
            [exchange_id],
        )
        row = cursor.fetchone()
        if not row:
            raise ValidationError("مستند المقايضة غير موجود.")
        cursor.execute(
            """
            SELECT gl.id, gl.item_id, i.code, i.name, gl.warehouse_id, w.name,
                   gl.quantity, gl.unit_value, gl.line_total, gl.unit_cost
            FROM invoice_exchange_goods_lines gl
            JOIN items i ON i.id=gl.item_id
            JOIN warehouses w ON w.id=gl.warehouse_id
            WHERE gl.settlement_id=%s ORDER BY gl.id
            """,
            [exchange_id],
        )
        lines = cursor.fetchall()
    return {
        "id": row[0], "voucher_no": row[1], "invoice_type": row[2],
        "invoice_id": row[3] or row[4], "customer_id": row[5], "supplier_id": row[6],
        "cash_amount": str(row[7]), "goods_amount": str(row[8]),
        "total_amount": str(row[9]), "cash_settlement_id": row[10], "status": row[11],
        "goods_lines": [{
            "id": x[0], "item_id": x[1], "item_code": x[2], "item_name": x[3],
            "warehouse_id": x[4], "warehouse_name": x[5], "quantity": str(x[6]),
            "unit_value": str(x[7]), "line_total": str(x[8]), "unit_cost": str(x[9]),
        } for x in lines],
    }


@transaction.atomic
def create_invoice_exchange(*, invoice_type, invoice_id, cash_amount="0",
                            financial_account_id=None, goods_lines=None,
                            idempotency_key="", payment_method="cash",
                            settlement_date=None, reference_no="", notes=""):
    if invoice_type not in ("sales", "purchase"):
        raise ValidationError("نوع الفاتورة غير صحيح.")
    key = str(idempotency_key or "").strip()
    if not key or len(key) > 70:
        raise ValidationError("مفتاح منع التكرار مطلوب وبحد أقصى 70 حرفًا.")
    if payment_method not in ("cash", "bank_transfer", "cheque", "other"):
        raise ValidationError("طريقة الدفع غير صحيحة.")
    try:
        settled_on = date.fromisoformat(str(settlement_date or timezone.localdate()))
    except (TypeError, ValueError):
        raise ValidationError("تاريخ التسوية غير صحيح.")
    reference_no = str(reference_no or "")
    if len(reference_no) > 80:
        raise ValidationError("رقم المرجع لا يمكن أن يتجاوز 80 حرفًا.")
    if not isinstance(goods_lines, list) or any(not isinstance(x, dict) for x in goods_lines):
        raise ValidationError("بنود البضاعة المتبادلة غير صحيحة.")
    cash = _decimal(cash_amount or "0", "المبلغ النقدي").quantize(CENT, rounding=ROUND_HALF_UP)
    if cash < ZERO:
        raise ValidationError("المبلغ النقدي لا يمكن أن يكون سالبًا.")

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"invoice-exchange:{key}"])
        cursor.execute(
            "SELECT id, request_fingerprint FROM invoice_exchange_settlements WHERE idempotency_key=%s FOR UPDATE",
            [key],
        )
        existing = cursor.fetchone()

    invoice_model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
    try:
        invoice = invoice_model.objects.select_for_update().get(pk=_identifier(invoice_id, "الفاتورة"))
    except invoice_model.DoesNotExist:
        raise ValidationError("الفاتورة غير موجودة.")
    if invoice.status != "posted":
        raise ValidationError("لا يمكن إجراء مقايضة إلا على فاتورة مرحلة.")
    party_type = "customer" if invoice_type == "sales" else "supplier"
    party_id = invoice.customer_id if invoice_type == "sales" else invoice.supplier_id
    normalized, seen, goods_total = [], set(), ZERO
    for raw in goods_lines:
        item_id = _identifier(raw.get("item_id"), "الصنف")
        warehouse_id = _identifier(raw.get("warehouse_id"), "المخزن")
        if item_id in seen:
            raise ValidationError("لا يمكن تكرار الصنف أكثر من مرة في مستند المقايضة.")
        seen.add(item_id)
        quantity = _decimal(raw.get("quantity"), "الكمية")
        unit_value = _decimal(raw.get("unit_value"), "قيمة وحدة البضاعة").quantize(CENT, rounding=ROUND_HALF_UP)
        if quantity <= 0 or quantity != quantity.quantize(Decimal("0.001")) or unit_value <= 0:
            raise ValidationError("الكمية يجب أن تكون موجبة حتى 3 منازل، وقيمة الوحدة أكبر من صفر بعد التقريب لأقرب قرش.")
        line_total = (quantity * unit_value).quantize(CENT, rounding=ROUND_HALF_UP)
        goods_total += line_total
        normalized.append({
            "item_id": item_id, "warehouse_id": warehouse_id, "quantity": quantity,
            "unit_value": unit_value, "line_total": line_total,
        })
    goods_total = goods_total.quantize(CENT, rounding=ROUND_HALF_UP)
    total = cash + goods_total
    if total <= ZERO:
        raise ValidationError("أدخل مبلغًا نقديًا أو بند بضاعة واحدًا على الأقل.")

    account_id = None
    if cash > ZERO:
        account_id = _identifier(financial_account_id, "الحساب المالي")
    elif financial_account_id not in (None, "", 0, "0"):
        raise ValidationError("لا تحدد حسابًا ماليًا إذا لم يوجد جزء نقدي.")

    fingerprint_data = {
        "invoice_type": invoice_type, "invoice_id": invoice.pk, "party_id": party_id,
        "cash": str(cash), "account_id": account_id, "payment_method": payment_method,
        "settlement_date": settled_on.isoformat(),
        "reference_no": str(reference_no or ""), "notes": str(notes or ""),
        "goods": [{
            "item_id": x["item_id"], "warehouse_id": x["warehouse_id"],
            "quantity": str(x["quantity"]), "unit_value": str(x["unit_value"]),
        } for x in normalized],
    }
    fingerprint = hashlib.sha256(json.dumps(
        fingerprint_data, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")).hexdigest()
    if existing:
        if existing[1] != fingerprint:
            raise ValidationError("مفتاح منع التكرار مستخدم مع بيانات مقايضة مختلفة.")
        return _exchange_data(existing[0])

    if cash > ZERO:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT account_type, currency_code FROM financial_accounts WHERE id=%s AND is_active=TRUE FOR UPDATE",
                [account_id],
            )
            account_row = cursor.fetchone()
            if not account_row:
                raise ValidationError("اختر حساب خزينة أو بنك نشطًا.")
            if account_row[1] != "EGP":
                raise ValidationError("يجب أن تكون عملة حساب المقايضة بالجنيه المصري.")
            if payment_method == "cash" and account_row[0] != "cash":
                raise ValidationError("الدفع النقدي يتطلب اختيار حساب خزينة.")
            if payment_method in ("bank_transfer", "cheque") and account_row[0] != "bank":
                raise ValidationError("التحويل البنكي أو الشيك يتطلب اختيار حساب بنكي.")
            if invoice_type == "purchase":
                cursor.execute(
                    "SELECT balance FROM v_financial_account_balances WHERE account_id=%s",
                    [account_id],
                )
                balance = cursor.fetchone()
                if not balance or Decimal(balance[0]) < cash:
                    raise ValidationError("رصيد الخزينة أو البنك غير كافٍ لسداد الجزء النقدي للمورد.")

    allocation_column = "sales_invoice_id" if invoice_type == "sales" else "purchase_invoice_id"
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT COALESCE(SUM(a.amount),0)
            FROM party_settlement_allocations a
            JOIN party_settlements s ON s.id=a.settlement_id AND s.status='posted'
            WHERE a.{allocation_column}=%s
            """,
            [invoice.pk],
        )
        cash_already = Decimal(cursor.fetchone()[0])
        cursor.execute(
            f"SELECT COALESCE(SUM(goods_amount),0) FROM invoice_exchange_settlements WHERE {allocation_column}=%s AND status='posted'",
            [invoice.pk],
        )
        goods_already = Decimal(cursor.fetchone()[0])
        # The invoice is already locked; read the latest effective total before
        # authorizing another exchange against its remaining balance.
        cursor.execute(
            f"SELECT new_total FROM invoice_corrections WHERE {allocation_column}=%s "
            "ORDER BY id DESC LIMIT 1",
            [invoice.pk],
        )
        correction = cursor.fetchone()
    effective_total = Decimal(correction[0]) if correction else Decimal(invoice.total_amount)
    outstanding = effective_total - cash_already - goods_already
    if total > outstanding:
        raise ValidationError(f"إجمالي المقايضة يتجاوز المتبقي على الفاتورة ({outstanding.quantize(CENT)} جنيه).")

    # Acquire inventory row locks in one deterministic order for both posting
    # and reversal: all warehouses, then all items, then stock advisory locks.
    warehouse_ids = sorted({line["warehouse_id"] for line in normalized})
    item_ids = sorted({line["item_id"] for line in normalized})
    warehouses = {
        row.pk: row for row in Warehouse.objects.select_for_update()
        .filter(pk__in=warehouse_ids, branch_id=invoice.branch_id, is_active=True)
        .order_by("pk")
    }
    items = {
        row.pk: row for row in Item.objects.select_for_update()
        .filter(pk__in=item_ids, is_active=True)
        .order_by("pk")
    }
    if len(warehouses) != len(warehouse_ids) or len(items) != len(item_ids):
        raise ValidationError("الصنف أو المخزن غير نشط أو المخزن لا يتبع فرع الفاتورة.")
    stock_lock_keys = sorted(
        f"exchange-stock:{line['warehouse_id']}:{line['item_id']}" for line in normalized
    )
    with connection.cursor() as cursor:
        for lock_key in stock_lock_keys:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [lock_key])

    prepared = []
    for line in normalized:
        warehouse = warehouses[line["warehouse_id"]]
        item = items[line["item_id"]]
        if invoice_type == "purchase":
            on_hand, unit_cost = _average_stock_cost(warehouse_id=warehouse.pk, item_id=item.pk)
            if on_hand < line["quantity"]:
                raise ValidationError(f"الرصيد غير كافٍ للصنف {item.name} لإتمام تسوية البضاعة مع المورد.")
            if unit_cost is None:
                raise ValidationError(f"لا توجد تكلفة مخزون صالحة للصنف {item.name}.")
        else:
            unit_cost = line["unit_value"].quantize(FOUR)
        prepared.append((line, warehouse, item, unit_cost))

    voucher = _next_number("invoice_exchange", "EX")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO invoice_exchange_settlements
              (voucher_no, invoice_type, sales_invoice_id, purchase_invoice_id,
               customer_id, supplier_id, cash_amount, goods_amount, total_amount,
               financial_account_id, status, idempotency_key, request_fingerprint)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'posted',%s,%s) RETURNING id
            """,
            [voucher, invoice_type, invoice.pk if invoice_type == "sales" else None,
             invoice.pk if invoice_type == "purchase" else None,
             party_id if invoice_type == "sales" else None,
             party_id if invoice_type == "purchase" else None,
             cash, goods_total, total, account_id, key, fingerprint],
        )
        exchange_id = cursor.fetchone()[0]

    for index, (line, warehouse, item, unit_cost) in enumerate(prepared, 1):
        movement = StockMovement.objects.create(
            warehouse=warehouse, item=item,
            movement_type="purchase_receipt" if invoice_type == "sales" else "sales_issue",
            quantity=line["quantity"], direction=1 if invoice_type == "sales" else -1,
            unit_cost=unit_cost, reference_no=voucher,
            idempotency_key=f"invoice-exchange:{exchange_id}:line:{index}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO invoice_exchange_goods_lines
                  (settlement_id,item_id,warehouse_id,quantity,unit_value,line_total,unit_cost,stock_movement_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [exchange_id, item.pk, warehouse.pk, line["quantity"],
                 line["unit_value"], line["line_total"], unit_cost, movement.pk],
            )

    if goods_total > ZERO:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type,customer_id,supplier_id,transaction_type,debit,credit,reference_no,idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [party_type, party_id if invoice_type == "sales" else None,
                 party_id if invoice_type == "purchase" else None,
                 "receipt" if invoice_type == "sales" else "payment",
                 goods_total if invoice_type == "purchase" else ZERO,
                 goods_total if invoice_type == "sales" else ZERO,
                 voucher, f"invoice-exchange-goods:{exchange_id}"],
            )

    cash_settlement_id = None
    if cash > ZERO:
        cash_voucher = _next_number("customer_receipt" if invoice_type == "sales" else "supplier_payment",
                                    "CR" if invoice_type == "sales" else "SP")
        cash_key = f"invoice-exchange-cash:{exchange_id}"
        cash_fingerprint = hashlib.sha256(f"{exchange_id}:{cash}:{account_id}:{payment_method}".encode()).hexdigest()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO party_settlements
                  (voucher_no,party_type,customer_id,supplier_id,settlement_type,financial_account_id,
                   amount,payment_method,settlement_date,reference_no,notes,idempotency_key,request_fingerprint)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                """,
                [cash_voucher, party_type, party_id if invoice_type == "sales" else None,
                 party_id if invoice_type == "purchase" else None,
                 "receipt" if invoice_type == "sales" else "payment", account_id, cash,
                 payment_method, settled_on, reference_no or voucher,
                 notes or f"الجزء النقدي من المقايضة {voucher}", cash_key, cash_fingerprint],
            )
            cash_settlement_id = cursor.fetchone()[0]
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type,customer_id,supplier_id,transaction_type,debit,credit,reference_no,idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [party_type, party_id if invoice_type == "sales" else None,
                 party_id if invoice_type == "purchase" else None,
                 "receipt" if invoice_type == "sales" else "payment",
                 cash if invoice_type == "purchase" else ZERO,
                 cash if invoice_type == "sales" else ZERO,
                 cash_voucher, f"settlement:{cash_key}"],
            )
            cursor.execute(
                """
                INSERT INTO financial_account_transactions
                  (account_id,settlement_id,transaction_type,direction,amount,reference_no,idempotency_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                """,
                [account_id, cash_settlement_id,
                 "customer_receipt" if invoice_type == "sales" else "supplier_payment",
                 1 if invoice_type == "sales" else -1, cash, cash_voucher,
                 f"settlement-cash:{cash_settlement_id}"],
            )
            cursor.execute(
                f"INSERT INTO party_settlement_allocations (settlement_id,{allocation_column},amount) VALUES (%s,%s,%s)",
                [cash_settlement_id, invoice.pk, cash],
            )
            cursor.execute(
                "UPDATE invoice_exchange_settlements SET cash_settlement_id=%s WHERE id=%s",
                [cash_settlement_id, exchange_id],
            )

    AuditLog.objects.create(
        entity_type="invoice_exchange", entity_id=exchange_id, action="posted",
        details={"voucher_no": voucher, "invoice_type": invoice_type, "invoice_id": invoice.pk,
                 "party_id": party_id, "cash_amount": str(cash), "goods_amount": str(goods_total),
                 "total_amount": str(total), "cash_settlement_id": cash_settlement_id},
    )
    return _exchange_data(exchange_id)


@transaction.atomic
def reverse_invoice_exchange(*, exchange_id):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id,voucher_no,invoice_type,cash_amount,goods_amount,cash_settlement_id,status,"
            "sales_invoice_id,purchase_invoice_id "
            "FROM invoice_exchange_settlements WHERE id=%s FOR UPDATE", [exchange_id],
        )
        header = cursor.fetchone()
    if not header:
        raise ValidationError("مستند المقايضة غير موجود.")
    (exchange_id, voucher, invoice_type, cash, goods, cash_settlement_id, status,
     sales_invoice_id, purchase_invoice_id) = header
    if status == "reversed":
        return _exchange_data(exchange_id)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT gl.id,gl.item_id,gl.warehouse_id,gl.quantity,gl.unit_cost
            FROM invoice_exchange_goods_lines gl
            WHERE gl.settlement_id=%s ORDER BY gl.id FOR UPDATE
            """, [exchange_id],
        )
        lines = cursor.fetchall()
        cursor.execute(
            "SELECT customer_id,supplier_id FROM invoice_exchange_settlements WHERE id=%s", [exchange_id]
        )
        customer_id, supplier_id = cursor.fetchone()

    # Match invoice-exchange posting lock order: invoice, warehouses by ID,
    # then items by ID. This serializes reversals with all stock issuances and
    # prevents two multi-warehouse reversals from deadlocking in opposite order.
    invoice_model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
    invoice_id = sales_invoice_id if invoice_type == "sales" else purchase_invoice_id
    if not invoice_id:
        raise ValidationError("الفاتورة الأصلية للمقايضة غير موجودة.")
    invoice_model.objects.select_for_update().get(pk=invoice_id)
    warehouse_ids = sorted({row[2] for row in lines})
    item_ids = sorted({row[1] for row in lines})
    if warehouse_ids:
        locked_warehouses = list(
            Warehouse.objects.select_for_update().filter(pk__in=warehouse_ids).order_by("pk")
        )
        if len(locked_warehouses) != len(warehouse_ids):
            raise ValidationError("أحد مخازن المقايضة لم يعد موجودًا.")
    if item_ids:
        locked_items = list(Item.objects.select_for_update().filter(pk__in=item_ids).order_by("pk"))
        if len(locked_items) != len(item_ids):
            raise ValidationError("أحد أصناف المقايضة لم يعد موجودًا.")
    stock_lock_keys = sorted(
        f"exchange-stock:{warehouse_id}:{item_id}"
        for _, item_id, warehouse_id, _, _ in lines
    )
    with connection.cursor() as cursor:
        for lock_key in stock_lock_keys:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [lock_key])

    for line_id, item_id, warehouse_id, quantity, unit_cost in lines:
        reversal_cost = unit_cost
        if invoice_type == "sales":
            on_hand, current_average_cost = _average_stock_cost(warehouse_id=warehouse_id, item_id=item_id)
            if on_hand < Decimal(quantity):
                raise ValidationError("لا يمكن عكس المقايضة: رصيد البضاعة المستلمة لم يعد كافيًا في المخزن.")
            if current_average_cost is None:
                raise ValidationError("لا يمكن عكس المقايضة: متوسط تكلفة المخزون الحالي غير صالح.")
            reversal_cost = current_average_cost
        StockMovement.objects.create(
            warehouse_id=warehouse_id, item_id=item_id, movement_type="reversal",
            quantity=quantity, direction=-1 if invoice_type == "sales" else 1,
            unit_cost=reversal_cost, reference_no=f"REV-{voucher}",
            idempotency_key=f"invoice-exchange:{exchange_id}:reverse:line:{line_id}",
        )

    with connection.cursor() as cursor:
        if goods > ZERO:
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type,customer_id,supplier_id,transaction_type,debit,credit,reference_no,idempotency_key)
                VALUES (%s,%s,%s,'reversal',%s,%s,%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                ["customer" if invoice_type == "sales" else "supplier", customer_id, supplier_id,
                 goods if invoice_type == "sales" else ZERO,
                 goods if invoice_type == "purchase" else ZERO,
                 f"REV-{voucher}", f"invoice-exchange-goods-reversal:{exchange_id}"],
            )
        if cash_settlement_id:
            cursor.execute(
                """
                SELECT voucher_no,party_type,customer_id,supplier_id,amount,status,financial_account_id
                FROM party_settlements WHERE id=%s FOR UPDATE
                """, [cash_settlement_id],
            )
            cash_row = cursor.fetchone()
            if cash_row and cash_row[5] == "posted":
                cash_voucher, ptype, cid, sid, amount, _, account_id = cash_row
                cursor.execute(
                    "SELECT id FROM financial_accounts WHERE id=%s FOR UPDATE", [account_id]
                )
                if ptype == "customer":
                    cursor.execute(
                        "SELECT balance FROM v_financial_account_balances WHERE account_id=%s",
                        [account_id],
                    )
                    balance = cursor.fetchone()
                    if not balance or Decimal(balance[0]) < Decimal(amount):
                        raise ValidationError("لا يمكن عكس المقايضة: رصيد الخزينة لا يكفي لرد الجزء النقدي.")
                cursor.execute(
                    """
                    INSERT INTO invoice_party_ledger
                      (party_type,customer_id,supplier_id,transaction_type,debit,credit,reference_no,idempotency_key)
                    VALUES (%s,%s,%s,'reversal',%s,%s,%s,%s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    [ptype, cid, sid, amount if ptype == "customer" else ZERO,
                     amount if ptype == "supplier" else ZERO,
                     f"REV-{cash_voucher}", f"settlement-reversal:{cash_settlement_id}"],
                )
                cursor.execute(
                    """
                    INSERT INTO financial_account_transactions
                      (account_id,settlement_id,transaction_type,direction,amount,reference_no,idempotency_key)
                    VALUES (%s,%s,'reversal',%s,%s,%s,%s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    [account_id, cash_settlement_id, -1 if ptype == "customer" else 1,
                     amount, f"REV-{cash_voucher}", f"settlement-cash-reversal:{cash_settlement_id}"],
                )
                cursor.execute(
                    "UPDATE party_settlements SET status='reversed',reversed_at=%s WHERE id=%s",
                    [timezone.now(), cash_settlement_id],
                )
        cursor.execute(
            "UPDATE invoice_exchange_settlements SET status='reversed',reversed_at=%s WHERE id=%s",
            [timezone.now(), exchange_id],
        )
    AuditLog.objects.create(
        entity_type="invoice_exchange", entity_id=exchange_id, action="reversed",
        details={"voucher_no": voucher, "cash_amount": str(cash), "goods_amount": str(goods)},
    )
    return _exchange_data(exchange_id)


def list_invoice_exchanges(*, invoice_type, invoice_id):
    if invoice_type not in ("sales", "purchase"):
        raise ValidationError("نوع الفاتورة غير صحيح.")
    invoice_id = _identifier(invoice_id, "الفاتورة")
    column = "sales_invoice_id" if invoice_type == "sales" else "purchase_invoice_id"
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id FROM invoice_exchange_settlements WHERE {column}=%s ORDER BY id DESC",
            [invoice_id],
        )
        ids = [row[0] for row in cursor.fetchall()]
    return [_exchange_data(exchange_id) for exchange_id in ids]
