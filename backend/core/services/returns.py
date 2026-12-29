from __future__ import annotations

from datetime import date
import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Mapping

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from ..models import (
    AuditLog,
    Customer,
    Item,
    CustomerBalanceTransaction,
    CustomerCreditUsage,
    CustomerRefund,
    ItemConsumptionRule,
    ItemConsumptionTier,
    ReturnCalculation,
    ReturnHeader,
    ReturnLine,
    SalesInvoiceLine,
    PurchaseInvoiceLine,
    ReturnPieceDetail,
    StockMovement,
    Supplier,
    SupplierBalanceTransaction,
    SupplierCreditSettlement,
    SupplierRefund,
    Warehouse,
)

MONEY = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def _audit(entity_type: str, entity_id: int, action: str, details: dict) -> None:
    AuditLog.objects.create(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        details=details,
    )


def _months_elapsed(start: date, end: date) -> int:
    if end < start:
        raise ValidationError("تاريخ الحساب لا يمكن أن يسبق تاريخ الفاتورة الأصلية.")
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(0, months)


@transaction.atomic
def inspect_return_line(
    *, return_id: int, line_id: int, accepted_quantity: Decimal,
    rejected_quantity: Decimal, rejection_reason: str = "",
) -> ReturnLine:
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    if header.status not in ("received", "inspecting"):
        raise ValidationError("لا يمكن تعديل الفحص بعد انتهاء مرحلة الفحص.")
    line = ReturnLine.objects.select_for_update().get(pk=line_id, return_header=header)
    accepted = Decimal(accepted_quantity)
    rejected = Decimal(rejected_quantity)
    if accepted < 0 or rejected < 0 or accepted + rejected != line.requested_quantity:
        raise ValidationError("يجب توزيع كامل الكمية المطلوبة بين المقبول والمرفوض.")
    if rejected > 0 and not rejection_reason.strip():
        raise ValidationError("يجب تسجيل سبب رفض الكمية المرفوضة.")
    line.accepted_quantity = accepted
    line.rejected_quantity = rejected
    line.rejection_reason = rejection_reason.strip() or None
    line.save(update_fields=["accepted_quantity", "rejected_quantity", "rejection_reason"])
    if header.status == "received":
        header.status = "inspecting"
        header.save(update_fields=["status"])
    _audit("return", header.pk, "line_inspected", {
        "line_id": line.pk,
        "accepted_quantity": str(accepted),
        "rejected_quantity": str(rejected),
        "rejection_reason": line.rejection_reason,
    })
    return line


@transaction.atomic
def inspect_return_pieces(*, return_id: int, line_id: int, pieces: list[dict]) -> ReturnLine:
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    if header.status not in ("received", "inspecting"):
        raise ValidationError("لا يمكن تعديل الفحص بعد انتهاء مرحلة الفحص.")
    line = ReturnLine.objects.select_for_update().get(pk=line_id, return_header=header)
    existing = {p.pk: p for p in ReturnPieceDetail.objects.select_for_update().filter(return_line=line)}
    if not existing or not isinstance(pieces, list) or not pieces or len(pieces) > len(existing):
        raise ValidationError("يجب فحص جميع القطع المسجلة.")
    seen = set()
    accepted = rejected = 0
    reasons = []
    for raw in pieces:
        piece_id = int(raw["id"])
        if piece_id in seen or piece_id not in existing:
            raise ValidationError("بيانات القطعة غير صحيحة أو مكررة.")
        seen.add(piece_id)
        status = raw.get("inspection_status")
        reason = str(raw.get("rejection_reason") or "").strip()
        if status not in ("accepted", "rejected") or (status == "rejected" and not reason):
            raise ValidationError("حدد نتيجة فحص كل قطعة وسبب رفض القطعة المرفوضة.")
        piece = existing[piece_id]
        active_suppliers = set(line.item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))
        if active_suppliers and piece.supplier_id not in active_suppliers:
            if len(active_suppliers) == 1:
                piece.supplier_id = next(iter(active_suppliers))
            else:
                raise ValidationError(f"القطعة {piece.piece_code}: اختر الشركة المسؤولة عن القطعة.")
        piece.inspection_status = status
        piece.rejection_reason = reason if status == "rejected" else None
        piece.save(update_fields=["inspection_status", "rejection_reason", "supplier"])
        if status == "accepted": accepted += 1
        else:
            rejected += 1
            reasons.append(f"{piece.piece_code}: {reason}")
    all_pieces = list(existing.values())
    accepted = sum(p.inspection_status == "accepted" for p in all_pieces)
    rejected = sum(p.inspection_status == "rejected" for p in all_pieces)
    reasons = [f"{p.piece_code}: {p.rejection_reason}" for p in all_pieces if p.inspection_status == "rejected"]
    if accepted + rejected == len(all_pieces):
        return inspect_return_line(return_id=return_id, line_id=line_id, accepted_quantity=accepted, rejected_quantity=rejected, rejection_reason="؛ ".join(reasons))
    line.accepted_quantity, line.rejected_quantity = accepted, rejected
    line.rejection_reason = "؛ ".join(reasons) or None
    line.save(update_fields=["accepted_quantity", "rejected_quantity", "rejection_reason"])
    if header.status == "received":
        header.status = "inspecting"
        header.save(update_fields=["status"])
    return line


def _calculate_production_pieces(line, rule, calculation_date, manual_inputs, invoice_date):
    pieces = list(ReturnPieceDetail.objects.select_for_update().filter(return_line=line, inspection_status="accepted"))
    if len(pieces) != line.accepted_quantity:
        raise ValidationError(f"الصنف {line.item.name}: يجب فحص القطع المقبولة وتسجيل تاريخ إنتاجها.")
    total = ZERO
    elapsed_values, tiers, types, rates, reasons = [], [], [], [], []
    for piece in pieces:
        supplied = manual_inputs.get(f"piece:{piece.pk}") or {}
        basis = supplied.get("date_basis") or piece.consumption_date_basis or "invoice"
        if basis not in ("invoice", "production"):
            raise ValidationError("نوع تاريخ الاستهلاك غير صحيح.")
        start_date = piece.production_date if basis == "production" else invoice_date
        if not start_date:
            raise ValidationError(f"القطعة {piece.piece_code}: تاريخ الإنتاج مطلوب.")
        if start_date > calculation_date:
            raise ValidationError(f"القطعة {piece.piece_code}: تاريخ بداية الاستهلاك بعد تاريخ الحساب.")
        elapsed = _months_elapsed(start_date, calculation_date)
        elapsed_values.append(elapsed)
        if elapsed > 12:
            supplied = manual_inputs.get(f"piece:{piece.pk}")
            if not supplied: raise ValidationError(f"القطعة {piece.piece_code}: أدخل الاستهلاك اليدوي وسببه.")
            try:
                raw_amount = Decimal(str(supplied.get("amount", "0")))
                if not raw_amount.is_finite(): raise ValueError()
                amount = money(raw_amount)
            except (InvalidOperation, TypeError, ValueError):
                raise ValidationError(f"القطعة {piece.piece_code}: قيمة الاستهلاك اليدوي غير صحيحة.")
            reason = str(supplied.get("reason", "")).strip()
            if not reason or amount < 0 or amount > line.original_unit_price:
                raise ValidationError(f"القطعة {piece.piece_code}: الاستهلاك اليدوي أو السبب غير صحيح.")
            kind, tier_no, rate = "manual", None, amount
            reasons.append(f"{piece.piece_code}: {reason}")
        else:
            tier_no = min(12, max(1, elapsed))
            tier = ItemConsumptionTier.objects.filter(rule=rule, month_number=tier_no).first()
            if not tier: raise ValidationError(f"لا توجد شريحة استهلاك للشهر {tier_no} للقطعة {piece.piece_code}.")
            kind, rate = tier.value_type, tier.value
            amount = money(line.original_unit_price * rate / Decimal("100")) if kind == "percent" else min(money(rate), money(line.original_unit_price))
        piece.consumption_date_basis = basis
        piece.elapsed_months, piece.consumption_type = elapsed, kind
        piece.consumption_amount, piece.manual_reason = amount, reason if kind == "manual" else None
        piece.consumption_rate_snapshot = rate if kind in ("percent", "fixed") else None
        piece.save(update_fields=[
            "consumption_date_basis", "elapsed_months", "consumption_type",
            "consumption_amount", "consumption_rate_snapshot", "manual_reason",
        ])
        total += amount
        tiers.append(tier_no); types.append(kind); rates.append(rate)
    mixed = len(set(zip(types, tiers, rates))) > 1
    return money(total), max(elapsed_values), None if mixed else tiers[0], "mixed" if mixed else types[0], ZERO if mixed else rates[0], "؛ ".join(reasons) or None


@transaction.atomic
def calculate_return(
    *, return_id: int, calculation_date: date | None = None,
    manual_inputs: Mapping[int, Mapping[str, object]] | None = None,
) -> list[ReturnCalculation]:
    calculation_date = calculation_date or timezone.localdate()
    manual_inputs = manual_inputs or {}
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)

    if header.status != "inspecting":
        raise ValidationError("يجب أن يكون المرتجع في حالة قيد الفحص قبل الحساب.")
    invoice = header.original_sales_invoice if header.return_type == "sales" else header.original_purchase_invoice
    invoice_date = invoice.invoice_date if invoice else (header.original_invoice_date or header.request_date)
    lines = list(
        ReturnLine.objects.select_for_update()
        .filter(return_header=header)
        .select_related("item")
        .order_by("pk")
    )
    if not lines:
        raise ValidationError("لا يمكن حساب مرتجع بدون أصناف.")
    if any(
        line.accepted_quantity + line.rejected_quantity != line.requested_quantity
        for line in lines
    ):
        raise ValidationError("يجب إنهاء فحص جميع الكميات قبل الحساب.")

    # Consumption basis is selected once per original invoice section. A return
    # may contain several invoices, but accepted pieces belonging to one invoice
    # must never mix invoice-date and production-date calculations.
    basis_by_invoice = {}
    source_model = SalesInvoiceLine if header.return_type == "sales" else PurchaseInvoiceLine
    for line in lines:
        if line.original_invoice_line_id:
            source_invoice_id = source_model.objects.filter(
                pk=line.original_invoice_line_id
            ).values_list("invoice_id", flat=True).first()
            invoice_group = ("invoice", source_invoice_id)
        elif line.external_invoice_no:
            invoice_group = ("external", line.external_invoice_no, line.original_invoice_date)
        else:
            invoice_group = ("return", header.pk)
        if header.return_type != "sales":
            continue
        for piece in line.pieces.filter(inspection_status="accepted"):
            supplied = manual_inputs.get(f"piece:{piece.pk}") or {}
            basis = supplied.get("date_basis") or piece.consumption_date_basis or "invoice"
            if basis not in ("invoice", "production"):
                raise ValidationError("نوع تاريخ الاستهلاك غير صحيح.")
            previous = basis_by_invoice.setdefault(invoice_group, basis)
            if previous != basis:
                raise ValidationError(
                    "يجب توحيد أساس تاريخ الاستهلاك لكل فاتورة؛ اختر تاريخ الفاتورة أو تاريخ الإنتاج لجميع قطع الفاتورة."
                )

    base_invoice_date = invoice_date
    results: list[ReturnCalculation] = []
    for line in lines:
        line_invoice_date = line.original_invoice_date or base_invoice_date
        if line.original_invoice_line_id:
            source_model = SalesInvoiceLine if header.return_type == "sales" else PurchaseInvoiceLine
            line_invoice_date = source_model.objects.get(pk=line.original_invoice_line_id).invoice.invoice_date
        invoice_date = line_invoice_date
        gross = money(line.accepted_quantity * line.original_unit_price)
        consumption = ZERO
        applied_tier = None
        consumption_type = None
        rate_or_unit = ZERO
        manual_reason = None
        rule_id = None
        elapsed = _months_elapsed(invoice_date, calculation_date)

        if line.accepted_quantity > 0 and header.return_type == "sales":
            # Select the policy effective on the original invoice date, including
            # inactive historical versions. Calculated return rows preserve their
            # own rate/amount snapshots and are not changed by later policy edits.
            rule = (
                ItemConsumptionRule.objects.filter(
                    item_id=line.item_id,
                    effective_from__lte=invoice_date,
                )
                .filter(Q(effective_to__isnull=True) | Q(effective_to__gte=invoice_date))
                .order_by("-effective_from")
                .first()
            )

            if rule is None:
                raise ValidationError(
                    f"الصنف {line.item.name}: لا توجد سياسة استهلاك سارية بتاريخ الفاتورة الأصلية. "
                    "سجّل سياسة الاستهلاك لهذا الصنف ثم أعد حساب المرتجع."
                )

            rule_id = rule.pk
            if line.pieces.filter(inspection_status="accepted").exists():
                consumption, elapsed, applied_tier, consumption_type, rate_or_unit, manual_reason = _calculate_production_pieces(line, rule, calculation_date, manual_inputs, invoice_date)
            elif elapsed > 12:
                supplied = manual_inputs.get(line.pk) or manual_inputs.get(str(line.pk))
                if not supplied:
                    raise ValidationError(
                        f"الصنف {line.item.name}: يلزم إدخال الاستهلاك اليدوي وسببه بعد 12 شهرًا."
                    )
                try:
                    manual_amount = Decimal(str(supplied.get("amount", "0")))
                except (InvalidOperation, TypeError, ValueError):
                    raise ValidationError("قيمة الاستهلاك اليدوي غير صحيحة.")
                if not manual_amount.is_finite():
                    raise ValidationError("قيمة الاستهلاك اليدوي غير صحيحة.")
                consumption = money(manual_amount)
                manual_reason = str(supplied.get("reason", "")).strip()
                if not manual_reason:
                    raise ValidationError("سبب الاستهلاك اليدوي مطلوب.")
                if consumption < 0 or consumption > gross:
                    raise ValidationError("الاستهلاك اليدوي يجب أن يكون بين صفر وقيمة المرتجع المقبول.")
                consumption_type = "manual"
                rate_or_unit = consumption
            else:
                tier_number = min(12, max(1, elapsed))
                tier = ItemConsumptionTier.objects.filter(
                    rule=rule, month_number=tier_number
                ).first()
                if tier is None:
                    raise ValidationError(
                        f"لا توجد شريحة استهلاك للشهر رقم {tier_number} للصنف {line.item.name}."
                    )
                applied_tier = tier_number
                consumption_type = tier.value_type
                rate_or_unit = tier.value
                if tier.value_type == "percent":
                    consumption = money(gross * tier.value / Decimal("100"))
                else:
                    consumption = money(line.accepted_quantity * tier.value)
                consumption = min(consumption, gross)

        due = money(gross - consumption)
        calculation, _ = ReturnCalculation.objects.update_or_create(
            return_line=line,
            defaults={
                "policy_rule_id": rule_id,
                "invoice_date_snapshot": invoice_date,
                "calculation_date": calculation_date,
                "elapsed_months": elapsed,
                "applied_tier": applied_tier,
                "consumption_type": consumption_type,
                "consumption_rate_or_unit": rate_or_unit,
                "accepted_gross": gross,
                "consumption_amount": consumption,
                "customer_due": due,
                "manual_reason": manual_reason,
            },
        )
        results.append(calculation)

    header.status = "calculated"
    header.save(update_fields=["status"])
    _audit("return", header.pk, "calculated", {
        "calculation_date": calculation_date.isoformat(),
        "return_type": header.return_type,
        "accepted_gross": str(sum((x.accepted_gross for x in results), ZERO)),
        "consumption": str(sum((x.consumption_amount for x in results), ZERO)),
        "customer_due": str(sum((x.customer_due for x in results), ZERO)),
    })
    return results


@transaction.atomic
def approve_return(*, return_id: int) -> ReturnHeader:
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    if header.status != "calculated":
        raise ValidationError("لا يمكن اعتماد المرتجع قبل إتمام الحساب.")
    line_count = ReturnLine.objects.filter(return_header=header).count()
    calculation_count = ReturnCalculation.objects.filter(return_line__return_header=header).count()
    if line_count == 0 or calculation_count != line_count:
        raise ValidationError("يجب حفظ نتيجة حساب لكل صنف قبل اعتماد المرتجع.")
    header.status = "approved"
    header.save(update_fields=["status"])
    _audit("return", header.pk, "approved", {})
    return header


def supplier_source_quantity(source, supplier_id):
    """Only fully inspected customer-return lines assigned to this supplier are eligible."""
    if source.return_header.return_type != "sales" or source.return_header.status != "posted":
        return ZERO
    pieces = source.pieces.filter(inspection_status="accepted")
    if Decimal(pieces.count()) != source.accepted_quantity:
        return ZERO
    if not source.item.supplier_links.filter(is_active=True, supplier_id=supplier_id).exists():
        return ZERO
    # A single customer-return line may contain pieces from several suppliers.
    # Count only the accepted pieces explicitly assigned to this supplier.
    return Decimal(pieces.filter(supplier_id=supplier_id).count())


def available_supplier_source_pieces(source, supplier_id, exclude_line_id=None):
    """Return only exact customer pieces not reserved or accepted by supplier returns."""
    if supplier_source_quantity(source, supplier_id) == ZERO:
        return ReturnPieceDetail.objects.none()
    # Legacy or partially created lines without a complete piece mapping cannot be
    # allocated safely: their quantity may already reserve any source piece.
    incomplete = ReturnLine.objects.filter(
        source_customer_return_line_id=source.pk,
        return_header__return_type="purchase",
        return_header__status__in=["received", "inspecting", "calculated", "approved"],
    )
    if exclude_line_id:
        incomplete = incomplete.exclude(pk=exclude_line_id)
    if incomplete.annotate(mapped_count=Count("pieces")).filter(mapped_count__lt=F("requested_quantity")).exists():
        return ReturnPieceDetail.objects.none()
    reservations = ReturnPieceDetail.objects.filter(
        return_line__source_customer_return_line_id=source.pk,
        return_line__return_header__return_type="purchase",
    ).filter(
        Q(return_line__return_header__status__in=["received", "inspecting", "calculated", "approved"], inspection_status__in=["pending", "accepted"]) |
        Q(return_line__return_header__status="posted", inspection_status="accepted")
    )
    if exclude_line_id:
        reservations = reservations.exclude(return_line_id=exclude_line_id)
    if reservations.filter(source_customer_piece__isnull=True).exists():
        return ReturnPieceDetail.objects.none()
    reservations = reservations.filter(source_customer_piece__isnull=False)
    return source.pieces.filter(inspection_status="accepted", supplier_id=supplier_id).exclude(
        pk__in=reservations.values("source_customer_piece_id")
    ).order_by("pk")


@transaction.atomic
def post_return(*, return_id: int, idempotency_key: str) -> ReturnHeader:
    if not idempotency_key or len(idempotency_key) > 100:
        raise ValidationError("مفتاح منع التكرار مطلوب وبحد أقصى 100 حرف.")
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)

    if header.status == "posted":
        if header.idempotency_key and header.idempotency_key != idempotency_key:
            raise ValidationError("هذا المرتجع مرحّل بالفعل بمفتاح تنفيذ مختلف.")
        return header
    if header.status != "approved":
        raise ValidationError("يجب اعتماد المرتجع قبل الترحيل.")
    if not header.warehouse_id:
        raise ValidationError("يجب تحديد مخزن للمرتجع قبل الترحيل.")
    collision = ReturnHeader.objects.filter(idempotency_key=idempotency_key).exclude(pk=header.pk).exists()
    if collision:
        raise ValidationError("مفتاح التنفيذ مستخدم في مرتجع آخر.")

    lines = list(
        ReturnLine.objects.select_for_update()
        .filter(return_header=header)
        .order_by("pk")
    )
    if not lines:
        raise ValidationError("لا يمكن ترحيل مرتجع بدون أصناف.")

    source_ids = sorted({line.source_customer_return_line_id for line in lines if line.source_customer_return_line_id and line.accepted_quantity > 0})
    sources = {}
    if header.return_type == "purchase":
        # Reversal locks customer-return source lines before the party and warehouse.
        # Use the same order here to avoid a posting/reversal deadlock.
        sources = {source.pk: source for source in ReturnLine.objects.select_for_update().filter(pk__in=source_ids).order_by("pk")}
        Supplier.objects.select_for_update().get(pk=header.supplier_id)

    # Serialize stock postings before checking an outbound purchase return.
    Warehouse.objects.select_for_update().get(pk=header.warehouse_id)

    if header.return_type == "purchase":
        requested_sources = {}
        for line in lines:
            if line.accepted_quantity <= 0:
                continue
            if not line.source_customer_return_line_id:
                raise ValidationError("لا يمكن ترحيل مرتجع المشتريات إلا من بضاعة مستلمة من مرتجع عميل مرحّل.")
            source = sources.get(line.source_customer_return_line_id)
            if source is None:
                raise ValidationError("مصدر مرتجع العميل غير موجود أو لم يعد متاحًا.")
            source_header = ReturnHeader.objects.get(pk=source.return_header_id)
            if source_header.return_type != "sales" or source_header.status != "posted":
                raise ValidationError("مصدر البضاعة يجب أن يكون مرتجع مبيعات مرحّل.")
            if source.item_id != line.item_id or source_header.warehouse_id != header.warehouse_id:
                raise ValidationError("صنف ومخزن مرتجع العميل يجب أن يطابقا مرتجع المورد.")
            requested_sources[source.pk] = requested_sources.get(source.pk, ZERO) + line.accepted_quantity
        # Lock source pieces only inside the posting transaction; lookup calls remain read-only.
        list(ReturnPieceDetail.objects.select_for_update().filter(return_line_id__in=source_ids, inspection_status="accepted").order_by("pk"))
        selected_piece_ids = set()
        for line in lines:
            if line.accepted_quantity <= 0:
                continue
            accepted_pieces = list(line.pieces.filter(inspection_status="accepted").order_by("pk"))
            if Decimal(len(accepted_pieces)) != line.accepted_quantity:
                raise ValidationError("يجب ربط كل قطعة مقبولة بقطعة أصلية من مرتجع العميل.")
            available_ids = set(available_supplier_source_pieces(
                sources[line.source_customer_return_line_id], header.supplier_id, exclude_line_id=line.pk
            ).values_list("pk", flat=True))
            for piece in accepted_pieces:
                source_piece_id = piece.source_customer_piece_id
                if not source_piece_id or source_piece_id not in available_ids or source_piece_id in selected_piece_ids:
                    raise ValidationError("قطعة مرتجع العميل الأصلية غير متاحة أو مستخدمة بالفعل.")
                selected_piece_ids.add(source_piece_id)
        for source_id, requested_qty in requested_sources.items():
            source = sources[source_id]
            used = ReturnLine.objects.filter(source_customer_return_line_id=source_id, return_header__return_type="purchase", return_header__supplier_id=header.supplier_id, return_header__status="posted").aggregate(total=Sum("accepted_quantity"))["total"] or ZERO
            eligible = supplier_source_quantity(source, header.supplier_id)
            if requested_qty > eligible - used:
                raise ValidationError(f"الكمية المتبقية والمؤهلة من مرتجع العميل للصنف {source.item.name} غير كافية أو القطع غير مخصصة للمورد.")
        requested_by_item: dict[int, Decimal] = {}
        for line in lines:
            requested_by_item[line.item_id] = requested_by_item.get(line.item_id, ZERO) + line.accepted_quantity
        with connection.cursor() as cursor:
            for item_id, requested_qty in requested_by_item.items():
                cursor.execute(
                    "SELECT COALESCE(on_hand_quantity, 0) FROM v_stock_balances "
                    "WHERE warehouse_id = %s AND item_id = %s",
                    [header.warehouse_id, item_id],
                )
                row = cursor.fetchone()
                on_hand = row[0] if row else Decimal("0")
                if requested_qty > on_hand:
                    raise ValidationError(
                        f"لا يمكن ترحيل مرتجع المشتريات: الرصيد المتاح للصنف رقم {item_id} غير كافٍ."
                    )

    if header.return_type == "sales":
        missing_cost_items = [
            line.item.name for line in lines
            if line.accepted_quantity > 0 and line.original_unit_cost is None
        ]
        if missing_cost_items:
            names = "، ".join(missing_cost_items)
            raise ValidationError(
                f"لا يمكن ترحيل مرتجع المبيعات قبل تسجيل تكلفة المخزون التاريخية للأصناف: {names}. "
                "راجع تكلفة سطر الفاتورة الأصلية ثم أنشئ طلب المرتجع من جديد."
            )
        calculations = {
            c.return_line_id: c
            for c in ReturnCalculation.objects.filter(return_line__return_header=header)
        }
        if len(calculations) != len(lines):
            raise ValidationError("نتائج حساب بعض الأصناف غير موجودة.")
        due_total = money(sum((calculations[x.pk].customer_due for x in lines), ZERO))
        if due_total > 0:
            CustomerBalanceTransaction.objects.create(
                customer=header.customer,
                return_header=header,
                transaction_type="return_credit",
                amount=due_total,
                direction=1,
                reference_no=header.return_no,
                notes="رصيد ناتج عن مرتجع مبيعات",
                idempotency_key=f"return:{header.pk}:credit",
            )
        movement_type = "sales_return"
        direction = 1
    else:
        movement_type = "purchase_return"
        direction = -1
        supplier_credit = money(sum(
            (line.accepted_quantity * line.original_unit_price for line in lines), ZERO
        ))
        if supplier_credit > 0:
            SupplierBalanceTransaction.objects.create(
                supplier=header.supplier,
                return_header=header,
                transaction_type="purchase_return_credit",
                amount=supplier_credit,
                direction=1,
                reference_no=header.return_no,
                notes="رصيد مستحق من المورد بسبب مرتجع مشتريات",
                idempotency_key=f"return:{header.pk}:supplier-credit",
            )

    for line in lines:
        if line.accepted_quantity <= 0:
            continue
        StockMovement.objects.create(
            warehouse=header.warehouse,
            item=line.item,
            return_header=header,
            movement_type=movement_type,
            quantity=line.accepted_quantity,
            direction=direction,
            unit_cost=(sources[line.source_customer_return_line_id].original_unit_cost if header.return_type == "purchase" else line.original_unit_cost),
            reference_no=header.return_no,
            idempotency_key=f"return:{header.pk}:line:{line.pk}:stock",
        )

    header.idempotency_key = idempotency_key
    header.status = "posted"
    header.posted_at = timezone.now()
    header.save(update_fields=["idempotency_key", "status", "posted_at"])
    _audit("return", header.pk, "posted", {
        "return_type": header.return_type,
        "accepted_lines": len([x for x in lines if x.accepted_quantity > 0]),
        "customer_credit": str(due_total) if header.return_type == "sales" else "0.00",
        "stock_direction": direction,
    })
    return header



@transaction.atomic
def reverse_posted_return(*, return_id: int, reason: str, actor_id: int) -> ReturnHeader:
    """Reverse an unconsumed posted return using compensating ledger entries."""
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ValidationError("سبب التصحيح مطلوب وبحد أقصى 500 حرف.")
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    if header.status != "posted":
        raise ValidationError("لا يمكن عكس مرتجع غير مرحّل.")
    if AuditLog.objects.filter(entity_type="return", entity_id=header.pk, action="reversed").exists():
        raise ValidationError("تم عكس هذا المرتجع مسبقًا.")
    # Serialize reversal with supplier-return creation and posting on the source lines.
    list(ReturnLine.objects.select_for_update().filter(return_header=header).order_by("pk"))
    if ReturnLine.objects.filter(source_customer_return_line__return_header=header).exclude(return_header__status__in=("cancelled", "rejected")).exists():
        raise ValidationError("يوجد مرتجع مورد مرتبط بهذا المرتجع؛ صحح المستندات التابعة أولًا.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM return_settlements WHERE return_id = %s", [header.pk])
        if cursor.fetchone():
            raise ValidationError("يوجد سند تسوية مرتبط؛ صحح التسوية أولًا.")
    party_model = Customer if header.return_type == "sales" else Supplier
    ledger_model = CustomerBalanceTransaction if header.return_type == "sales" else SupplierBalanceTransaction
    party_field = "customer_id" if header.return_type == "sales" else "supplier_id"
    party_id = getattr(header, party_field)
    party_model.objects.select_for_update().get(pk=party_id)
    originals = list(ledger_model.objects.select_for_update().filter(return_header=header))
    if originals:
        last = max(x.created_at for x in originals)
        if ledger_model.objects.filter(**{party_field: party_id}, created_at__gt=last).exclude(return_header=header).exists():
            raise ValidationError("توجد حركات مالية لاحقة؛ يلزم مراجعتها قبل التصحيح.")
    movements = list(StockMovement.objects.select_for_update().filter(return_header=header).order_by("pk"))
    warehouse_ids = sorted({x.warehouse_id for x in movements})
    list(Warehouse.objects.select_for_update().filter(pk__in=warehouse_ids).order_by("pk"))
    required_stock = {}
    for movement in movements:
        key = (movement.warehouse_id, movement.item_id)
        required_stock[key] = required_stock.get(key, ZERO) + movement.quantity * movement.direction
    for (warehouse_id, item_id), quantity in required_stock.items():
        if quantity > 0:
            balance = sum((x.quantity * x.direction for x in StockMovement.objects.filter(
                warehouse_id=warehouse_id, item_id=item_id)), ZERO)
            if balance < quantity:
                raise ValidationError("الرصيد الحالي لا يسمح بعكس المرتجع دون رصيد مخزون سالب.")
    stock_ids = []
    for movement in movements:
        reversal = StockMovement.objects.create(
            warehouse_id=movement.warehouse_id, item_id=movement.item_id,
            return_header=header, movement_type="reversal", quantity=movement.quantity,
            direction=-movement.direction, unit_cost=movement.unit_cost,
            reference_no=f"REV-{header.pk}", idempotency_key=f"return-reversal:{header.pk}:stock:{movement.pk}",
        )
        stock_ids.append(reversal.pk)
    ledger_ids = []
    for original in originals:
        values = {party_field: party_id, "return_header": header, "transaction_type": "reversal",
                  "amount": original.amount, "direction": -original.direction,
                  "reference_no": f"REV-{header.pk}", "notes": reason.strip(),
                  "idempotency_key": f"return-reversal:{header.pk}:ledger:{original.pk}"}
        ledger_ids.append(ledger_model.objects.create(**values).pk)
    previous = header.status
    # The database transition guard requires the reversal audit in the same transaction.
    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="reversed", details={
        "actor_id": actor_id, "reason": reason.strip(), "old_status": previous,
        "new_status": "cancelled", "stock_reversal_ids": stock_ids, "ledger_reversal_ids": ledger_ids,
    })
    header.status = "cancelled"
    header.save(update_fields=["status"])
    return header


def customer_available_credit(*, customer_id: int) -> Decimal:
    customer = Customer.objects.get(pk=customer_id)
    signed_total = ZERO
    rows = CustomerBalanceTransaction.objects.filter(customer_id=customer_id).values_list("amount", "direction")
    for amount, direction in rows:
        signed_total += amount * direction
    # The customer's opening_balance is an opening receivable (debit), not return credit.
    # Only posted credit-ledger movements may be used or refunded.
    return money(max(ZERO, signed_total))


@transaction.atomic
def use_customer_credit(
    *, customer_id: int, amount: Decimal, document_reference: str, idempotency_key: str,
) -> CustomerCreditUsage:
    value = money(Decimal(amount))
    if value <= 0:
        raise ValidationError("قيمة استخدام الرصيد يجب أن تكون أكبر من صفر.")
    if not document_reference.strip() or not idempotency_key:
        raise ValidationError("مرجع المستند ومفتاح منع التكرار مطلوبان.")
    customer = Customer.objects.select_for_update().get(pk=customer_id)
    existing = CustomerBalanceTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        usage = CustomerCreditUsage.objects.filter(balance_transaction=existing).first()
        if (
            existing.customer_id == customer.pk
            and existing.transaction_type == "purchase_use"
            and existing.direction == -1
            and existing.amount == value
            and existing.reference_no == document_reference
            and usage is not None
            and usage.amount == value
            and usage.document_reference == document_reference
        ):
            return usage
        raise ValidationError("مفتاح منع التكرار مستخدم مسبقًا بطلب مختلف.")
    available = customer_available_credit(customer_id=customer.pk)
    if value > available:
        raise ValidationError("قيمة الاستخدام أكبر من رصيد العميل المتاح.")
    movement = CustomerBalanceTransaction.objects.create(
        customer=customer,
        transaction_type="purchase_use",
        amount=value,
        direction=-1,
        reference_no=document_reference,
        idempotency_key=idempotency_key,
    )
    usage = CustomerCreditUsage.objects.create(
        customer=customer,
        balance_transaction=movement,
        document_reference=document_reference,
        amount=value,
    )
    _audit("customer", customer.pk, "credit_used", {
        "amount": str(value), "document_reference": document_reference,
        "balance_transaction_id": movement.pk,
    })
    return usage


@transaction.atomic
def refund_customer_credit(
    *, customer_id: int, amount: Decimal, refund_no: str,
    payment_method: str, financial_account_id: int | None, idempotency_key: str,
) -> CustomerRefund:
    value = money(Decimal(amount))
    if value <= 0:
        raise ValidationError("قيمة الاسترداد يجب أن تكون أكبر من صفر.")
    if not refund_no.strip() or len(refund_no.strip()) > 50 or not idempotency_key or len(idempotency_key) > 70:
        raise ValidationError("رقم الاسترداد مطلوب بحد أقصى 50 حرفًا، ومفتاح منع التكرار مطلوب بحد أقصى 70 حرفًا.")
    if payment_method not in ("cash", "bank", "bank_transfer", "cheque"):
        raise ValidationError("طريقة صرف الاسترداد يجب أن تكون نقدي أو تحويل بنكي أو شيك.")
    if not financial_account_id:
        raise ValidationError("اختر الخزينة أو الحساب البنكي الذي سيُصرف منه الاسترداد.")

    customer = Customer.objects.select_for_update().get(pk=customer_id)
    cash_key = f"customer-credit-cash:{idempotency_key}"
    existing = CustomerBalanceTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        refund = CustomerRefund.objects.filter(balance_transaction=existing).first()
        if not (
            existing.customer_id == customer.pk
            and existing.transaction_type == "cash_refund"
            and existing.direction == -1
            and existing.amount == value
            and existing.reference_no == refund_no
            and refund is not None
            and refund.customer_id == customer.pk
            and refund.amount == value
            and refund.refund_no == refund_no
            and refund.payment_method == payment_method
        ):
            raise ValidationError("مفتاح منع التكرار مستخدم مسبقًا بطلب مختلف.")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT account_id, amount, direction, transaction_type, reference_no "
                "FROM financial_account_transactions WHERE idempotency_key = %s",
                [cash_key],
            )
            prior_cash = cursor.fetchone()
        if not prior_cash or (
            prior_cash[0] != int(financial_account_id)
            or prior_cash[1] != value
            or prior_cash[2] != -1
            or prior_cash[3] != "adjustment"
            or prior_cash[4] != refund_no
        ):
            raise ValidationError("حركة الخزينة المرتبطة بمفتاح الاسترداد غير موجودة أو لا تطابق الطلب؛ راجع الحساب المالي قبل إعادة المحاولة.")
        return refund

    available = customer_available_credit(customer_id=customer.pk)
    if value > available:
        raise ValidationError("قيمة الاسترداد أكبر من رصيد العميل المتاح.")

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT account_type, currency_code FROM financial_accounts "
            "WHERE id = %s AND is_active = TRUE FOR UPDATE",
            [financial_account_id],
        )
        account = cursor.fetchone()
        if not account:
            raise ValidationError("حساب الصرف غير موجود أو غير نشط.")
        if account[1] != "EGP":
            raise ValidationError("حساب الصرف يجب أن تكون عملته الجنيه المصري.")
        if (payment_method == "cash" and account[0] != "cash") or (
            payment_method in ("bank", "bank_transfer", "cheque") and account[0] != "bank"
        ):
            raise ValidationError("طريقة الصرف لا تتوافق مع نوع الخزينة أو البنك المحدد.")
        # Read after acquiring the account lock to serialize concurrent cash withdrawals.
        cursor.execute(
            "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
            [financial_account_id],
        )
        balance_row = cursor.fetchone()
    if not balance_row or Decimal(balance_row[0]) < value:
        raise ValidationError("رصيد الخزينة أو البنك غير كافٍ لصرف الاسترداد.")

    movement = CustomerBalanceTransaction.objects.create(
        customer=customer,
        transaction_type="cash_refund",
        amount=value,
        direction=-1,
        reference_no=refund_no,
        idempotency_key=idempotency_key,
    )
    refund = CustomerRefund.objects.create(
        customer=customer,
        balance_transaction=movement,
        refund_no=refund_no,
        amount=value,
        payment_method=payment_method,
        paid_at=timezone.now(),
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO financial_account_transactions "
            "(account_id, settlement_id, transaction_type, direction, amount, reference_no, idempotency_key) "
            "VALUES (%s, NULL, %s, %s, %s, %s, %s)",
            [financial_account_id, "adjustment", -1, value, refund_no, cash_key],
        )
    _audit("customer", customer.pk, "credit_refunded", {
        "amount": str(value), "refund_no": refund_no,
        "payment_method": payment_method,
        "financial_account_id": financial_account_id,
        "balance_transaction_id": movement.pk,
    })
    return refund


def supplier_available_credit(*, supplier_id: int) -> Decimal:
    Supplier.objects.get(pk=supplier_id)
    signed_total = ZERO
    rows = SupplierBalanceTransaction.objects.filter(
        supplier_id=supplier_id
    ).values_list("amount", "direction")
    for amount, direction in rows:
        signed_total += amount * direction
    return money(signed_total)


@transaction.atomic
def use_supplier_credit(
    *, supplier_id: int, amount: Decimal, document_reference: str, idempotency_key: str,
) -> SupplierCreditSettlement:
    value = money(Decimal(amount))
    if value <= 0:
        raise ValidationError("قيمة التسوية يجب أن تكون أكبر من صفر.")
    if not document_reference.strip() or not idempotency_key:
        raise ValidationError("مرجع التسوية ومفتاح منع التكرار مطلوبان.")
    supplier = Supplier.objects.select_for_update().get(pk=supplier_id)
    existing = SupplierBalanceTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        if existing.supplier_id != supplier.pk or existing.transaction_type != "settlement_use":
            raise ValidationError("مفتاح التنفيذ مستخدم في حركة أخرى أو لمورد آخر.")
        settlement = SupplierCreditSettlement.objects.filter(balance_transaction=existing).first()
        if (
            settlement is not None
            and existing.direction == -1
            and existing.amount == value
            and existing.reference_no == document_reference
            and settlement.amount == value
            and settlement.document_reference == document_reference
        ):
            return settlement
        raise ValidationError("مفتاح منع التكرار مستخدم مسبقًا بطلب مختلف أو أن الحركة السابقة غير مكتملة.")
    if value > supplier_available_credit(supplier_id=supplier.pk):
        raise ValidationError("قيمة التسوية أكبر من رصيد المورد المتاح.")
    movement = SupplierBalanceTransaction.objects.create(
        supplier=supplier, transaction_type="settlement_use", amount=value,
        direction=-1, reference_no=document_reference, idempotency_key=idempotency_key,
    )
    settlement = SupplierCreditSettlement.objects.create(
        supplier=supplier, balance_transaction=movement,
        document_reference=document_reference, amount=value,
    )
    _audit("supplier", supplier.pk, "credit_settled", {
        "amount": str(value), "document_reference": document_reference,
        "balance_transaction_id": movement.pk,
    })
    return settlement


@transaction.atomic
def refund_supplier_credit(
    *, supplier_id: int, amount: Decimal, refund_no: str,
    payment_method: str, idempotency_key: str,
) -> SupplierRefund:
    value = money(Decimal(amount))
    if value <= 0:
        raise ValidationError("قيمة الاسترداد يجب أن تكون أكبر من صفر.")
    if not refund_no.strip() or not payment_method.strip() or not idempotency_key:
        raise ValidationError("رقم الاسترداد وطريقة الدفع ومفتاح منع التكرار مطلوبة.")
    supplier = Supplier.objects.select_for_update().get(pk=supplier_id)
    existing = SupplierBalanceTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        if existing.supplier_id != supplier.pk or existing.transaction_type != "cash_refund":
            raise ValidationError("مفتاح التنفيذ مستخدم في حركة أخرى أو لمورد آخر.")
        refund = SupplierRefund.objects.filter(balance_transaction=existing).first()
        if (
            refund is not None
            and existing.direction == -1
            and existing.amount == value
            and existing.reference_no == refund_no
            and refund.amount == value
            and refund.refund_no == refund_no
            and refund.payment_method == payment_method
        ):
            return refund
        raise ValidationError("مفتاح منع التكرار مستخدم مسبقًا بطلب مختلف أو أن الحركة السابقة غير مكتملة.")
    if value > supplier_available_credit(supplier_id=supplier.pk):
        raise ValidationError("قيمة الاسترداد أكبر من رصيد المورد المتاح.")
    movement = SupplierBalanceTransaction.objects.create(
        supplier=supplier, transaction_type="cash_refund", amount=value,
        direction=-1, reference_no=refund_no, idempotency_key=idempotency_key,
    )
    refund = SupplierRefund.objects.create(
        supplier=supplier, balance_transaction=movement, refund_no=refund_no,
        amount=value, payment_method=payment_method, paid_at=timezone.now(),
    )
    _audit("supplier", supplier.pk, "credit_refunded", {
        "amount": str(value), "refund_no": refund_no, "payment_method": payment_method,
        "balance_transaction_id": movement.pk,
    })
    return refund


@transaction.atomic
def receive_supplier_credit_settlement(
    *, supplier_id: int, cash_amount: Decimal, payment_method: str,
    financial_account_id: int | None, document_reference: str,
    goods_lines: list[dict], idempotency_key: str,
):
    """Receive replacement goods and/or cash against an existing supplier credit."""
    if not idempotency_key or len(idempotency_key) > 70:
        raise ValidationError("مفتاح منع التكرار مطلوب وبحد أقصى 70 حرفًا.")
    if not document_reference.strip() or len(document_reference.strip()) > 45:
        raise ValidationError("مرجع التسوية مطلوب وبحد أقصى 45 حرفًا.")
    try:
        raw_cash = Decimal(str(cash_amount))
        if not raw_cash.is_finite() or raw_cash < 0:
            raise InvalidOperation
        cash = money(raw_cash)
        if raw_cash > 0 and cash == ZERO:
            raise InvalidOperation
    except (TypeError, ValueError, InvalidOperation):
        raise ValidationError("المبلغ النقدي غير صحيح.")
    if cash < ZERO:
        raise ValidationError("المبلغ النقدي لا يمكن أن يكون سالبًا.")
    if cash > ZERO and payment_method not in ("cash", "bank", "bank_transfer", "cheque"):
        raise ValidationError("طريقة استلام النقد غير صحيحة.")
    if cash > ZERO and not financial_account_id:
        raise ValidationError("اختر حساب الخزينة أو البنك الذي استلم النقدية.")
    if cash == ZERO and (payment_method or financial_account_id):
        raise ValidationError("لا تحدد حسابًا أو طريقة دفع عند عدم وجود مبلغ نقدي.")

    if not isinstance(goods_lines, list):
        raise ValidationError("بنود البضاعة البديلة يجب أن تكون قائمة.")
    supplier = Supplier.objects.select_for_update().get(pk=supplier_id)
    if cash > ZERO:
        with connection.cursor() as cursor:
            cursor.execute("SELECT account_type, currency_code FROM financial_accounts WHERE id = %s AND is_active = TRUE FOR UPDATE", [financial_account_id])
            cash_account = cursor.fetchone()
        if not cash_account:
            raise ValidationError("حساب استلام النقدية غير موجود أو متوقف.")
        if cash_account[1] != "EGP":
            raise ValidationError("حساب استلام النقدية يجب أن تكون عملته EGP.")
        if (payment_method == "cash" and cash_account[0] != "cash") or (payment_method in ("bank", "bank_transfer", "cheque") and cash_account[0] != "bank"):
            raise ValidationError("طريقة الاستلام لا تتوافق مع نوع حساب الخزينة أو البنك.")
    prepared = []
    total_goods = ZERO
    seen = set()
    warehouses = {}
    warehouse_ids = set()

    def settlement_identifier(value):
        if isinstance(value, bool):
            raise ValueError
        identifier = int(value)
        if identifier <= 0 or Decimal(str(value)) != identifier:
            raise ValueError
        return identifier

    for raw in goods_lines:
        if not isinstance(raw, dict):
            raise ValidationError("بيانات بند البضاعة البديلة غير صحيحة.")
        try:
            warehouse_ids.add(settlement_identifier(raw.get("warehouse_id")))
        except (TypeError, ValueError, OverflowError):
            raise ValidationError("بيانات الصنف أو المخزن أو الكمية أو التكلفة غير صحيحة.")
    # Different suppliers can settle into the same warehouses. Always acquire
    # warehouse locks in primary-key order to avoid reverse-order deadlocks.
    for warehouse_id in sorted(warehouse_ids):
        try:
            warehouses[warehouse_id] = Warehouse.objects.select_for_update().get(pk=warehouse_id, is_active=True)
        except Warehouse.DoesNotExist:
            raise ValidationError("مخزن استلام البضاعة غير موجود أو غير نشط.")
    for raw in goods_lines:
        if not isinstance(raw, dict):
            raise ValidationError("بيانات بند البضاعة البديلة غير صحيحة.")
        try:
            item_id = settlement_identifier(raw.get("item_id"))
            warehouse_id = settlement_identifier(raw.get("warehouse_id"))
            quantity = Decimal(str(raw.get("quantity")))
            unit_cost = Decimal(str(raw.get("unit_cost")))
        except (TypeError, ValueError, OverflowError, InvalidOperation):
            raise ValidationError("بيانات الصنف أو المخزن أو الكمية أو التكلفة غير صحيحة.")
        if not quantity.is_finite() or not unit_cost.is_finite() or quantity <= 0 or unit_cost <= 0:
            raise ValidationError("كمية وسعر تكلفة البضاعة البديلة يجب أن يكونا أكبر من صفر.")
        try:
            quantity = quantity.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            unit_cost = unit_cost.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            raise ValidationError("كمية أو تكلفة البضاعة البديلة خارج النطاق المسموح.")
        if quantity <= 0 or unit_cost <= 0:
            raise ValidationError("الكمية أو تكلفة الوحدة أقل من دقة التخزين المسموح بها.")
        if (item_id, warehouse_id) in seen:
            raise ValidationError("لا تكرر الصنف والمخزن في نفس التسوية.")
        seen.add((item_id, warehouse_id))
        try:
            item = Item.objects.get(pk=item_id, is_active=True)
        except Item.DoesNotExist:
            raise ValidationError("الصنف البديل غير موجود أو غير نشط.")
        warehouse = warehouses[warehouse_id]
        try:
            line_amount = money(quantity * unit_cost)
            total_goods = money(total_goods + line_amount)
        except InvalidOperation:
            raise ValidationError("إجمالي تكلفة البضاعة البديلة خارج النطاق المسموح.")
        if line_amount <= ZERO:
            raise ValidationError("قيمة بند البضاعة البديلة أقل من دقة العملة المسموح بها.")
        prepared.append((item, warehouse, quantity, unit_cost, line_amount))

    fingerprint_data = {
        "supplier_id": supplier.pk, "cash_amount": str(cash),
        "payment_method": payment_method, "financial_account_id": financial_account_id,
        "document_reference": document_reference,
        "goods_lines": [[item.pk, warehouse.pk, str(quantity), str(unit_cost)]
                        for item, warehouse, quantity, unit_cost, _ in prepared],
    }
    fingerprint = hashlib.sha256(json.dumps(fingerprint_data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    prior_audit = AuditLog.objects.filter(
        entity_type="supplier", entity_id=supplier.pk, action="credit_settlement_received",
        details__idempotency_key=idempotency_key,
    ).first()
    if prior_audit:
        if prior_audit.details.get("request_fingerprint") != fingerprint:
            raise ValidationError("مفتاح منع التكرار أُعيد استخدامه ببيانات تسوية مختلفة.")
        if prior_audit.details.get("response"):
            return prior_audit.details["response"]
    if cash == ZERO and total_goods == ZERO:
        raise ValidationError("أدخل مبلغًا نقديًا أو صنفًا بديلًا واحدًا على الأقل.")
    try:
        total = money(cash + total_goods)
    except InvalidOperation:
        raise ValidationError("إجمالي البضاعة والنقد خارج النطاق المسموح.")
    already_applied = ZERO
    for suffix in (":goods", ":cash"):
        prior = SupplierBalanceTransaction.objects.filter(
            supplier=supplier, idempotency_key=f"{idempotency_key}{suffix}"
        ).first()
        if prior:
            expected_type = "settlement_use" if suffix == ":goods" else "cash_refund"
            if prior.transaction_type != expected_type or prior.direction != -1:
                raise ValidationError("مفتاح منع التكرار مستخدم في حركة مورد مختلفة.")
            try:
                already_applied = money(already_applied + prior.amount)
            except InvalidOperation:
                raise ValidationError("إجمالي حركات التسوية السابقة خارج النطاق المسموح.")
    try:
        available_with_retry = money(supplier_available_credit(supplier_id=supplier.pk) + already_applied)
    except InvalidOperation:
        raise ValidationError("رصيد المورد خارج النطاق المسموح.")
    if total > available_with_retry:
        raise ValidationError("إجمالي البضاعة والنقد أكبر من رصيد المورد المتاح.")

    prior_stock_count = StockMovement.objects.filter(
        idempotency_key__startswith=f"{idempotency_key}:stock:"
    ).count()
    if prior_stock_count not in (0, len(prepared)):
        raise ValidationError("مفتاح منع التكرار مرتبط بعدد مختلف من حركات استلام البضاعة.")

    goods_settlement = None
    if total_goods > ZERO:
        goods_settlement = use_supplier_credit(
            supplier_id=supplier.pk, amount=total_goods,
            document_reference=f"{document_reference}-GOODS",
            idempotency_key=f"{idempotency_key}:goods",
        )
        for index, (item, warehouse, quantity, unit_cost, line_amount) in enumerate(prepared, 1):
            movement_key = f"{idempotency_key}:stock:{index}"
            existing = StockMovement.objects.filter(idempotency_key=movement_key).first()
            if existing:
                if (existing.item_id != item.pk or existing.warehouse_id != warehouse.pk
                    or existing.quantity != quantity or existing.unit_cost != unit_cost
                    or existing.direction != 1 or existing.movement_type != "purchase_receipt"):
                    raise ValidationError("مفتاح منع التكرار مستخدم مع حركة مخزون مختلفة.")
            else:
                StockMovement.objects.create(
                    warehouse=warehouse, item=item, movement_type="purchase_receipt",
                    quantity=quantity, direction=1, unit_cost=unit_cost,
                    reference_no=f"{document_reference}-G{index}",
                    idempotency_key=movement_key,
                )

    cash_refund = None
    if cash > ZERO:
        cash_refund = refund_supplier_credit(
            supplier_id=supplier.pk, amount=cash,
            refund_no=f"{document_reference}-CASH",
            payment_method=payment_method,
            idempotency_key=f"{idempotency_key}:cash",
        )
        cash_transaction_key = f"supplier-credit-cash:{idempotency_key}"
        with connection.cursor() as cursor:
            cursor.execute("SELECT account_id, amount, direction, transaction_type, reference_no FROM financial_account_transactions WHERE idempotency_key = %s", [cash_transaction_key])
            prior_cash = cursor.fetchone()
            if prior_cash:
                if (prior_cash[0] != int(financial_account_id) or prior_cash[1] != cash or prior_cash[2] != 1 or prior_cash[3] != "adjustment" or prior_cash[4] != f"{document_reference}-CASH"):
                    raise ValidationError("مفتاح التسوية النقدية مستخدم في حركة خزينة أو بنك مختلفة.")
            else:
                cursor.execute("INSERT INTO financial_account_transactions (account_id, settlement_id, transaction_type, direction, amount, reference_no, idempotency_key) VALUES (%s, NULL, %s, %s, %s, %s, %s)", [financial_account_id, "adjustment", 1, cash, f"{document_reference}-CASH", cash_transaction_key])
    response = {
        "supplier_id": supplier.pk, "document_reference": document_reference,
        "goods_amount": str(total_goods), "cash_amount": str(cash),
        "total_amount": str(total),
        "financial_account_id": financial_account_id if cash > ZERO else None,
        "remaining_credit": str(supplier_available_credit(supplier_id=supplier.pk)),
        "goods_settlement_id": goods_settlement.pk if goods_settlement else None,
        "cash_refund_id": cash_refund.pk if cash_refund else None,
    }
    _audit("supplier", supplier.pk, "credit_settlement_received", {
        **response, "goods_lines": len(prepared), "idempotency_key": idempotency_key,
        "request_fingerprint": fingerprint, "response": response,
    })
    return response
