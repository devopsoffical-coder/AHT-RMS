from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ..models import (
    AuditLog,
    Customer,
    CustomerBalanceTransaction,
    CustomerCreditUsage,
    CustomerRefund,
    ReturnCalculation,
    ReturnHeader,
    ReturnLine,
    StockMovement,
    Warehouse,
    Item,
)

MONEY = Decimal("0.01")
QUANTITY = Decimal("0.001")
COST = Decimal("0.0001")
ZERO = Decimal("0.00")


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def _positive_decimal(value, label: str, places: Decimal) -> Decimal:
    try:
        if isinstance(value, bool):
            raise ValidationError(f"قيمة {label} غير صحيحة.")
        result = Decimal(str(value))
        limit = Decimal("100000000000") if places == QUANTITY else Decimal("1000000000000")
        if not result.is_finite() or result < 0 or result >= limit:
            raise ValidationError(f"قيمة {label} خارج حدود قاعدة البيانات.")
        if result.as_tuple().exponent < places.as_tuple().exponent:
            raise ValidationError(f"قيمة {label} تتجاوز الدقة المسموحة.")
        # Decimal.quantize can itself raise InvalidOperation for extreme exponents
        # or precision. Convert that into a field validation error, not a 500.
        normalized = result.quantize(places, rounding=ROUND_HALF_UP)
    except ValidationError:
        raise
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        raise ValidationError(f"قيمة {label} غير صحيحة أو تتجاوز الدقة المسموحة.")
    if not normalized.is_finite():
        raise ValidationError(f"قيمة {label} غير صحيحة.")
    return normalized


def _positive_id(value, label: str) -> int:
    if isinstance(value, bool):
        raise ValidationError(f"معرّف {label} غير صحيح.")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isascii() and value.isdigit():
        if len(value.lstrip("0")) > 19:
            raise ValidationError(f"معرّف {label} يتجاوز الحد المسموح.")
        result = int(value)
    else:
        raise ValidationError(f"معرّف {label} غير صحيح.")
    if result <= 0 or result > 9223372036854775807:
        raise ValidationError(f"معرّف {label} يجب أن يكون رقمًا موجبًا صالحًا.")
    return result


def _stock_cost_and_quantity(*, warehouse_id: int, item_id: int):
    # Use the same canonical balance view as return posting and inventory screens.
    # Calculate the weighted cost from the immutable movement ledger, but never
    # derive available quantity from a second, potentially divergent calculation.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COALESCE(on_hand_quantity, 0)
            FROM v_stock_balances
            WHERE warehouse_id = %s AND item_id = %s
            """,
            [warehouse_id, item_id],
        )
        balance_row = cursor.fetchone()
        quantity = Decimal(balance_row[0]) if balance_row else Decimal("0")
        cursor.execute(
            """
            SELECT COALESCE(SUM(quantity * direction * unit_cost), 0)
            FROM stock_movements
            WHERE warehouse_id = %s AND item_id = %s
            """,
            [warehouse_id, item_id],
        )
        value = Decimal(cursor.fetchone()[0])
    if quantity <= 0:
        return quantity, None
    return quantity, (value / quantity).quantize(COST, rounding=ROUND_HALF_UP)


def get_return_settlement(*, return_id: int):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, return_id, customer_id, voucher_no, entitlement_amount,
                   cash_amount, goods_amount, remaining_credit, financial_account_id,
                   status, idempotency_key, created_at
            FROM return_settlements WHERE return_id = %s
            """,
            [return_id],
        )
        row = cursor.fetchone()
        if not row:
            return None
        settlement = {
            "id": row[0], "return_id": row[1], "customer_id": row[2],
            "voucher_no": row[3], "entitlement_amount": str(row[4]),
            "cash_amount": str(row[5]), "goods_amount": str(row[6]),
            "remaining_credit": str(row[7]), "financial_account_id": row[8],
            "status": row[9], "idempotency_key": row[10],
            "created_at": row[11].isoformat(),
        }
        cursor.execute(
            """
            SELECT gl.id, gl.item_id, i.code, i.name, gl.warehouse_id, w.name,
                   gl.quantity, gl.unit_sale_price, gl.line_total, gl.unit_cost, i.model
            FROM return_settlement_goods_lines gl
            JOIN items i ON i.id = gl.item_id
            JOIN warehouses w ON w.id = gl.warehouse_id
            WHERE gl.settlement_id = %s ORDER BY gl.id
            """,
            [row[0]],
        )
        settlement["goods_lines"] = [{
            "id": x[0], "item_id": x[1], "item_code": x[2], "item_name": x[3],
            "warehouse_id": x[4], "warehouse_name": x[5],
            "quantity": str(x[6]), "unit_sale_price": str(x[7]),
            "line_total": str(x[8]), "unit_cost": str(x[9]), "item_model": x[10],
        } for x in cursor.fetchall()]
        cursor.execute(
            """
            SELECT cm.id, cm.account_id, fa.code, fa.name, cm.amount,
                   cm.reference_no, cm.created_at
            FROM return_settlement_cash_movements cm
            JOIN financial_accounts fa ON fa.id = cm.account_id
            WHERE cm.settlement_id = %s ORDER BY cm.id
            """,
            [row[0]],
        )
        settlement["cash_movements"] = [{
            "id": x[0], "account_id": x[1], "account_code": x[2],
            "account_name": x[3], "amount": str(x[4]),
            "reference_no": x[5], "created_at": x[6].isoformat(),
        } for x in cursor.fetchall()]
        return settlement


@transaction.atomic
def create_return_settlement(
    *, return_id: int, cash_amount: Decimal, financial_account_id: int | None,
    goods_lines: list[dict], idempotency_key: str,
):
    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or idempotency_key != idempotency_key.strip()
        or len(idempotency_key) > 120
    ):
        raise ValidationError("مفتاح منع التكرار مطلوب دون مسافات زائدة وبحد أقصى 120 حرفًا.")

    try:
        header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    except ReturnHeader.DoesNotExist:
        raise ValidationError("المرتجع المطلوب غير موجود.")
    if header.return_type != "sales" or not header.customer_id:
        raise ValidationError("تسوية النقد والبضاعة البديلة متاحة لمرتجعات المبيعات فقط.")
    if header.status != "posted":
        raise ValidationError("يجب ترحيل المرتجع واعتماد مستحق العميل قبل التسوية.")

    def fingerprint(payload):
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
            separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    legacy_fingerprint = fingerprint({"cash_amount": str(cash_amount),
        "financial_account_id": financial_account_id, "goods_lines": goods_lines or []})
    if not isinstance(goods_lines, list):
        raise ValidationError("بنود البضاعة البديلة يجب أن تكون قائمة.")
    canonical_goods = []
    for raw in goods_lines:
        if not isinstance(raw, dict):
            raise ValidationError("بيانات بند البضاعة البديلة غير صحيحة.")
        item_id = _positive_id(raw.get("item_id"), "الصنف")
        warehouse_id = _positive_id(raw.get("warehouse_id"), "المخزن")
        canonical_goods.append({"item_id": item_id, "warehouse_id": warehouse_id,
            "quantity": str(_positive_decimal(raw.get("quantity"), "الكمية", QUANTITY)),
            "unit_sale_price": str(_positive_decimal(raw.get("unit_sale_price"), "سعر البيع المعتمد", MONEY))})
    request_fingerprint = fingerprint({"cash_amount": str(_positive_decimal(cash_amount, "المبلغ النقدي", MONEY)),
        "financial_account_id": financial_account_id, "goods_lines": canonical_goods})
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT idempotency_key, request_fingerprint FROM return_settlements WHERE return_id = %s",
            [header.pk],
        )
        existing_row = cursor.fetchone()
    if existing_row:
        if existing_row[0] == idempotency_key and existing_row[1] in (request_fingerprint, legacy_fingerprint):
            return get_return_settlement(return_id=header.pk)
        if existing_row[0] == idempotency_key:
            raise ValidationError("مفتاح منع التكرار أُعيد استخدامه ببيانات تسوية مختلفة.")
        raise ValidationError("تم إنشاء تسوية لهذا المرتجع بالفعل؛ لا يمكن إنشاء تسوية ثانية.")

    collision = connection.cursor()
    try:
        collision.execute("SELECT 1 FROM return_settlements WHERE idempotency_key = %s", [idempotency_key])
        if collision.fetchone():
            raise ValidationError("مفتاح منع التكرار مستخدم في تسوية أخرى.")
    finally:
        collision.close()

    try:
        customer = Customer.objects.select_for_update().get(pk=header.customer_id)
    except Customer.DoesNotExist:
        raise ValidationError("العميل المرتبط بالمرتجع غير موجود.")
    calculations = list(
        ReturnCalculation.objects.filter(return_line__return_header=header)
        .select_related("return_line")
        .order_by("return_line_id")
    )
    line_count = ReturnLine.objects.filter(return_header=header).count()
    if not calculations or len(calculations) != line_count:
        raise ValidationError("نتائج حساب المرتجع غير مكتملة.")
    entitlement = _money(sum((Decimal(x.customer_due) for x in calculations), ZERO))
    credit_rows = CustomerBalanceTransaction.objects.filter(customer=customer).values_list("amount", "direction")
    available_credit = _money(max(
        ZERO, sum((Decimal(amount) * direction for amount, direction in credit_rows), ZERO)
    ))
    if entitlement <= ZERO:
        raise ValidationError("لا يوجد مستحق مالي موجب لتسويته.")

    cash = _positive_decimal(cash_amount, "المبلغ النقدي", MONEY)
    if cash > ZERO and not financial_account_id:
        raise ValidationError("اختر الخزينة أو الحساب البنكي لصرف المبلغ النقدي.")
    if cash == ZERO and financial_account_id:
        raise ValidationError("لا تختَر حسابًا ماليًا إذا لم يوجد مبلغ نقدي.")

    prepared_lines = []
    seen = set()
    goods_total = ZERO
    for raw in goods_lines or []:
        item_id = _positive_id(raw.get("item_id"), "الصنف")
        warehouse_id = _positive_id(raw.get("warehouse_id"), "المخزن")
        if (item_id, warehouse_id) in seen:
            raise ValidationError("لا تكرر الصنف والمخزن في بنود البضاعة البديلة.")
        seen.add((item_id, warehouse_id))
        quantity = _positive_decimal(raw.get("quantity"), "الكمية", QUANTITY)
        unit_price = _positive_decimal(raw.get("unit_sale_price"), "سعر البيع المعتمد", MONEY)
        if quantity <= 0 or unit_price <= 0:
            raise ValidationError("كمية البضاعة البديلة وسعر بيعها يجب أن يكونا أكبر من صفر.")
        try:
            item = Item.objects.get(pk=item_id, is_active=True)
        except Item.DoesNotExist:
            raise ValidationError("الصنف البديل غير موجود أو غير نشط.")
        try:
            warehouse = Warehouse.objects.select_for_update().get(
                pk=warehouse_id, is_active=True, branch_id=header.branch_id
            )
        except Warehouse.DoesNotExist:
            raise ValidationError("مخزن البضاعة البديلة غير نشط أو لا يتبع فرع المرتجع.")
        on_hand, unit_cost = _stock_cost_and_quantity(
            warehouse_id=warehouse.pk, item_id=item.pk
        )
        if on_hand < quantity:
            raise ValidationError(
                f"الرصيد غير كافٍ للصنف {item.name}. المتاح {on_hand} والمطلوب {quantity}."
            )
        if unit_cost is None or unit_cost < 0:
            raise ValidationError(f"لا توجد تكلفة مخزون صحيحة للصنف {item.name}.")
        line_total = _money(quantity * unit_price)
        goods_total = _money(goods_total + line_total)
        prepared_lines.append({
            "item": item, "warehouse": warehouse, "quantity": quantity,
            "unit_sale_price": unit_price, "line_total": line_total,
            "unit_cost": unit_cost,
        })

    if cash + goods_total <= ZERO:
        raise ValidationError("أدخل مبلغًا نقديًا أو صنفًا بديلًا واحدًا على الأقل.")
    if cash + goods_total > entitlement:
        raise ValidationError(
            f"إجمالي النقد والبضاعة ({cash + goods_total}) يتجاوز مستحق المرتجع ({entitlement})."
        )

    if cash + goods_total > available_credit:
        raise ValidationError("رصيد العميل المتاح أقل من قيمة النقد والبضاعة البديلة المطلوبة؛ راجع استخدامات الرصيد السابقة.")

    account = None
    if cash > ZERO:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, code, name, account_type, currency_code, is_active "
                "FROM financial_accounts WHERE id = %s FOR UPDATE",
                [financial_account_id],
            )
            account = cursor.fetchone()
            if account:
                # Read the balance in a second statement after acquiring the row lock,
                # so a preceding cash/bank transaction committed while waiting is visible.
                cursor.execute(
                    "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                    [financial_account_id],
                )
                balance_row = cursor.fetchone()
            else:
                balance_row = None
        if not account or not account[5] or account[4] != "EGP":
            raise ValidationError("الحساب المالي غير موجود أو غير نشط أو عملته ليست الجنيه المصري.")
        if not balance_row or Decimal(balance_row[0]) < cash:
            raise ValidationError("رصيد الخزينة أو البنك غير كافٍ لصرف المبلغ المطلوب.")

    remaining_credit = _money(entitlement - cash - goods_total)
    voucher_no = f"RSET-{header.pk:08d}"
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO return_settlements
              (return_id, customer_id, voucher_no, entitlement_amount,
               cash_amount, goods_amount, remaining_credit, financial_account_id,
               idempotency_key, request_fingerprint)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id
            """,
            [header.pk, customer.pk, voucher_no, entitlement, cash, goods_total,
             remaining_credit, financial_account_id if cash > ZERO else None,
             idempotency_key, request_fingerprint],
        )
        settlement_id = cursor.fetchone()[0]

    if cash > ZERO:
        refund_no = f"{voucher_no}-CASH"
        cash_tx = CustomerBalanceTransaction.objects.create(
            customer=customer, return_header=header, transaction_type="cash_refund",
            amount=cash, direction=-1, reference_no=refund_no,
            notes=f"رد نقدي ضمن تسوية المرتجع {header.return_no}",
            idempotency_key=f"return-settlement:{settlement_id}:cash-credit",
        )
        CustomerRefund.objects.create(
            customer=customer, balance_transaction=cash_tx, refund_no=refund_no,
            amount=cash, payment_method="cash" if account[3] == "cash" else "bank_transfer",
            paid_at=timezone.now(),
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO return_settlement_cash_movements
                  (settlement_id, account_id, amount, reference_no, idempotency_key)
                VALUES (%s,%s,%s,%s,%s)
                """,
                [settlement_id, financial_account_id, cash, refund_no,
                 f"return-settlement:{settlement_id}:cash-account"],
            )

    for index, line in enumerate(prepared_lines, start=1):
        credit_tx = CustomerBalanceTransaction.objects.create(
            customer=customer, return_header=header, transaction_type="purchase_use",
            amount=line["line_total"], direction=-1,
            reference_no=f"{voucher_no}-GOODS-{index:03d}",
            notes=f"بضاعة بديلة ضمن تسوية المرتجع {header.return_no}",
            idempotency_key=f"return-settlement:{settlement_id}:goods-credit:{index}",
        )
        CustomerCreditUsage.objects.create(
            customer=customer, balance_transaction=credit_tx,
            document_reference=f"{voucher_no}-GOODS-{index:03d}",
            amount=line["line_total"],
        )
        movement = StockMovement.objects.create(
            warehouse=line["warehouse"], item=line["item"], return_header=header,
            movement_type="sales_issue", quantity=line["quantity"], direction=-1,
            unit_cost=line["unit_cost"],
            reference_no=f"{voucher_no}-GOODS-{index:03d}",
            idempotency_key=f"return-settlement:{settlement_id}:stock:{index}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO return_settlement_goods_lines
                  (settlement_id, item_id, warehouse_id, quantity, unit_sale_price,
                   line_total, unit_cost, stock_movement_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                [settlement_id, line["item"].pk, line["warehouse"].pk,
                 line["quantity"], line["unit_sale_price"], line["line_total"],
                 line["unit_cost"], movement.pk],
            )

    AuditLog.objects.create(
        entity_type="return_settlement", entity_id=settlement_id, action="posted",
        details={
            "return_id": header.pk, "return_no": header.return_no,
            "customer_id": customer.pk, "entitlement_amount": str(entitlement),
            "cash_amount": str(cash), "goods_amount": str(goods_total),
            "remaining_credit": str(remaining_credit),
            "financial_account_id": financial_account_id if cash > ZERO else None,
            "goods_lines": len(prepared_lines),
        },
    )
    return get_return_settlement(return_id=header.pk)
