"""Validation primitives for atomic posted-return corrections.

Validation helpers and the transactional posted-return correction service.
"""
from decimal import Decimal, InvalidOperation
from datetime import date
import re
import hashlib
import json
from django.core.exceptions import ValidationError

QTY = Decimal("0.001")
PRICE = Decimal("0.01")


def validate_correction(lines, changes):
    """Validate a complete set of edits before any ledger or inventory write.

    lines maps integer IDs to (requested, accepted, rejected, unit_price).
    changes maps integer IDs to dictionaries containing accepted_quantity,
    rejected_quantity and original_unit_price.
    """
    if not isinstance(lines, dict) or not isinstance(changes, dict):
        raise ValidationError("بيانات التصحيح غير صالحة.")
    if not changes:
        raise ValidationError("يجب تحديد صنف واحد على الأقل للتصحيح.")
    if len(changes) > 200:
        raise ValidationError("لا يمكن تصحيح أكثر من 200 صنف في العملية الواحدة.")
    result = {}
    corrected_codes = set()
    total_piece_changes = 0
    for line_id, change in changes.items():
        if isinstance(line_id, bool) or not isinstance(line_id, int) or line_id <= 0:
            raise ValidationError("معرّف صنف التصحيح غير صالح.")
        if line_id not in lines:
            raise ValidationError("صنف التصحيح لا يتبع المرتجع.")
        if not isinstance(change, dict) or not change or set(change) - {
            "accepted_quantity", "rejected_quantity", "original_unit_price", "rejection_reason", "pieces"
        }:
            raise ValidationError("حقول التصحيح غير صالحة.")
        requested, old_accepted, old_rejected, old_price = lines[line_id]
        def parse(field, old, quantum):
            try:
                raw = change.get(field, old)
                if isinstance(raw, bool):
                    raise ValueError()
                value = Decimal(str(raw))
                limit = Decimal("100000000000") if quantum == QTY else Decimal("1000000000000")
                if not value.is_finite() or value < 0 or value >= limit or value != value.quantize(quantum):
                    raise ValueError()
                return value.quantize(quantum)
            except (InvalidOperation, ValueError, TypeError):
                raise ValidationError("القيمة يجب أن تكون غير سالبة وبدقة صالحة.")
        accepted = parse("accepted_quantity", old_accepted, QTY)
        rejected = parse("rejected_quantity", old_rejected, QTY)
        price = parse("original_unit_price", old_price, PRICE)
        if accepted + rejected != requested:
            raise ValidationError("يجب أن يساوي مجموع المقبول والمرفوض الكمية المطلوبة.")
        rejection_reason = change.get("rejection_reason", None)
        if rejection_reason is not None and not isinstance(rejection_reason, str):
            raise ValidationError("سبب الرفض غير صالح.")
        if rejected > 0 and "rejection_reason" in change and not (rejection_reason or "").strip():
            raise ValidationError("يجب تسجيل سبب رفض الكمية المرفوضة.")
        if isinstance(rejection_reason, str) and len(rejection_reason.strip()) > 500:
            raise ValidationError("سبب الرفض لا يتجاوز 500 حرف.")
        if rejected == 0 and "rejection_reason" in change and (rejection_reason or "").strip():
            raise ValidationError("لا يمكن تسجيل سبب رفض دون كمية مرفوضة.")
        piece_changes = change.get("pieces")
        if piece_changes is not None:
            if not isinstance(piece_changes, list) or not piece_changes:
                raise ValidationError("بيانات تصحيح القطع غير صالحة.")
            total_piece_changes += len(piece_changes)
            if total_piece_changes > 200:
                raise ValidationError("لا يمكن تصحيح أكثر من 200 قطعة في العملية الواحدة.")
            seen = set()
            for entry in piece_changes:
                if (not isinstance(entry, dict) or not {"id", "status", "reason"}.issubset(entry) or set(entry) - {"id", "status", "reason", "source_customer_piece_id", "piece_code", "production_date", "manual_consumption_amount", "manual_reason"}
                        or isinstance(entry["id"], bool) or not isinstance(entry["id"], int) or entry["id"] <= 0
                        or entry["id"] in seen or ("source_customer_piece_id" in entry and (isinstance(entry["source_customer_piece_id"], bool) or not isinstance(entry["source_customer_piece_id"], int) or entry["source_customer_piece_id"] <= 0)) or not isinstance(entry["status"], str) or entry["status"] not in ("accepted", "rejected")
                        or not isinstance(entry["reason"], str) or len(entry["reason"].strip()) > 500
                        or (entry["status"] == "rejected" and not entry["reason"].strip())
                        or (entry["status"] == "accepted" and entry["reason"].strip())
                        or ("piece_code" in entry and (not isinstance(entry["piece_code"], str) or not re.fullmatch(r"[0-9]{2}-[0-9]{2}-[0-9]{6}", entry["piece_code"])))):
                    raise ValidationError("بيانات فحص القطعة المصححة غير صالحة.")
                if "production_date" in entry and entry["production_date"] is not None:
                    try:
                        if not isinstance(entry["production_date"], str) or date.fromisoformat(entry["production_date"]).isoformat() != entry["production_date"]:
                            raise ValueError()
                    except (TypeError, ValueError):
                        raise ValidationError("تاريخ الإنتاج المصحح غير صالح.")
                if ("manual_consumption_amount" in entry) != ("manual_reason" in entry):
                    raise ValidationError("قيمة الاستهلاك اليدوي وسببه يجب إرسالهما معًا.")
                if "manual_consumption_amount" in entry:
                    try:
                        raw_amount = entry["manual_consumption_amount"]
                        if isinstance(raw_amount, bool):
                            raise ValueError()
                        manual_amount = Decimal(str(raw_amount))
                        if not manual_amount.is_finite() or manual_amount < 0 or manual_amount != manual_amount.quantize(PRICE):
                            raise ValueError()
                    except (InvalidOperation, TypeError, ValueError):
                        raise ValidationError("قيمة الاستهلاك اليدوي غير صالحة.")
                    if not isinstance(entry["manual_reason"], str) or not entry["manual_reason"].strip() or len(entry["manual_reason"].strip()) > 500:
                        raise ValidationError("سبب الاستهلاك اليدوي مطلوب وبحد أقصى 500 حرف.")
                seen.add(entry["id"])
                if "piece_code" in entry:
                    if entry["piece_code"] in corrected_codes:
                        raise ValidationError("لا يمكن تكرار كود القطعة في طلب التصحيح.")
                    corrected_codes.add(entry["piece_code"])
        result[line_id] = {
            "accepted_quantity": accepted, "rejected_quantity": rejected,
            "original_unit_price": price,
            **({"pieces": piece_changes} if piece_changes is not None else {}),
            **({"rejection_reason": (rejection_reason or "").strip() or None} if "rejection_reason" in change else {}),
        }
    return result

from django.db import connection, transaction
from django.db.models import Sum
from .returns import _months_elapsed, money, supplier_source_quantity, available_supplier_source_pieces, supplier_available_credit
from ..models import (AuditLog, Customer, Supplier, ReturnHeader, ReturnLine,
    ReturnCalculation, ReturnPieceDetail, ItemConsumptionRule, ItemConsumptionTier,
    CustomerBalanceTransaction, SupplierBalanceTransaction, StockMovement, Warehouse, ItemSupplierLink)



def corrected_piece_consumption(*, piece, price, calculation):
    """Reprice only from the posted calculation snapshot, never a live tier."""
    amount = piece.consumption_amount
    if piece.consumption_type == "manual":
        pass
    elif piece.consumption_type in ("percent", "fixed"):
        month = min(12, max(1, piece.elapsed_months)) if piece.elapsed_months is not None else None
        rate = piece.consumption_rate_snapshot
        if rate is None and (month is not None and calculation is not None
                and month == calculation.applied_tier
                and piece.consumption_type == calculation.consumption_type):
            rate = calculation.consumption_rate_or_unit
        if rate is None:
            raise ValidationError(
                "لا يمكن إعادة تسعير القطعة دون لقطة سياسة الاستهلاك التاريخية؛ "
                "راجع سعر المرتجع قبل حفظ التصحيح."
            )
        if (not rate.is_finite() or rate < 0
                or (piece.consumption_type == "percent" and rate > Decimal("100"))):
            raise ValidationError("لقطة سياسة الاستهلاك غير صالحة.")
        amount = (money(price * rate / Decimal("100"))
                  if piece.consumption_type == "percent"
                  else min(money(rate), money(price)))
    else:
        raise ValidationError("نوع استهلاك القطعة غير صالح.")
    if amount is None or not amount.is_finite() or amount < 0 or amount > price:
        raise ValidationError("استهلاك القطعة يتجاوز السعر المصحح.")
    return amount


def corrected_price_amounts(*, quantity, price, calculation, pieces=(), original_price=None):
    gross = money(quantity * price)
    # Database amounts are numeric(14,2). Reject before any write instead of
    # letting PostgreSQL abort with an overflow after partial service work.
    if not gross.is_finite() or gross >= Decimal("1000000000000"):
        raise ValidationError("إجمالي التصحيح يتجاوز الحد المالي المسموح.")
    if calculation is None:
        return gross, Decimal("0.00"), gross
    if pieces and original_price is not None and price == original_price:
        # Preserve posted per-piece amounts on reason-only corrections.
        amounts = [piece.consumption_amount for piece in pieces]
        if any(amount is None or not amount.is_finite() or amount < 0 or amount > price
               for amount in amounts):
            raise ValidationError("استهلاك القطع المقبولة غير صالح أو يتجاوز السعر المصحح.")
        consumption = sum(amounts, Decimal("0.00"))
    elif pieces:
        consumption = sum((corrected_piece_consumption(
            piece=piece, price=price, calculation=calculation
        ) for piece in pieces), Decimal("0.00"))
    elif calculation.consumption_type == "manual":
        consumption = calculation.consumption_amount
    elif calculation.consumption_type in ("percent", "fixed"):
        rate = calculation.consumption_rate_or_unit
        if (not isinstance(rate, Decimal) or not rate.is_finite() or rate < 0
                or (calculation.consumption_type == "percent" and rate > Decimal("100"))):
            raise ValidationError("لقطة معدل الاستهلاك التاريخية غير صالحة.")
        consumption = (money(gross * rate / Decimal("100"))
                       if calculation.consumption_type == "percent"
                       else min(gross, money(quantity * rate)))
    elif calculation.consumption_type is None and calculation.consumption_amount == 0:
        consumption = Decimal("0.00")
    else:
        raise ValidationError("نوع الاستهلاك غير قابل لإعادة الحساب تلقائيًا.")
    if consumption is None or not consumption.is_finite() or consumption < 0 or consumption > gross:
        raise ValidationError("قيمة الاستهلاك غير صالحة أو تتجاوز السعر المصحح.")
    return gross, consumption, gross - consumption


def supplier_corrected_amounts(*, quantity, price, calculation):
    """Supplier credit is always accepted quantity times unit price, never consumption."""
    if calculation is not None and (calculation.consumption_type is not None
            or calculation.consumption_amount != Decimal("0.00")
            or calculation.policy_rule_id is not None):
        raise ValidationError("مرتجع المورد يحتوي على حساب استهلاك غير متوقع؛ راجع بياناته قبل التصحيح.")
    return corrected_price_amounts(quantity=quantity, price=price, calculation=None)


def restore_zero_quantity_policy(*, line, calculation):
    """Require a posted snapshot; current item tiers cannot prove historical terms."""
    if calculation.consumption_type is not None and calculation.policy_rule_id is not None:
        return
    raise ValidationError(
        "لا يمكن تحويل الكمية المرفوضة بالكامل إلى مقبولة دون لقطة سياسة "
        "الاستهلاك الأصلية. يلزم مسار تصحيح مخصص لحفظ السياسة التاريخية."
    )



def corrected_piece_policy_metadata(pieces, calculation, historical_pieces):
    """Summarize accepted snapshots without destroying a legacy rate fallback."""
    if not pieces:
        # Keep the last policy snapshot so a later audited reacceptance can
        # still use historical terms; zero monetary amounts are stored separately.
        return
    # Older posted rows may rely on the line calculation for their tier rate.
    # Preserve that fallback even when the legacy piece is currently rejected.
    # Otherwise a status-only correction could make a later price correction
    # or reacceptance impossible. Never invent a rate from current policy.
    if any(piece.consumption_type in ("percent", "fixed")
           and piece.consumption_rate_snapshot is None
           for piece in historical_pieces):
        return
    signatures = set()
    for piece in pieces:
        kind = piece.consumption_type
        if kind == "manual":
            tier, rate = None, piece.consumption_amount
        elif kind in ("percent", "fixed"):
            tier = min(12, max(1, piece.elapsed_months)) if piece.elapsed_months is not None else None
            rate = piece.consumption_rate_snapshot
            if rate is None and tier == calculation.applied_tier and kind == calculation.consumption_type:
                rate = calculation.consumption_rate_or_unit
            if tier is None or rate is None or not rate.is_finite() or rate < 0:
                raise ValidationError("لقطة سياسة استهلاك القطعة المقبولة غير مكتملة.")
        else:
            raise ValidationError("نوع استهلاك القطعة المقبولة غير صالح.")
        signatures.add((kind, tier, rate))
    if len(signatures) == 1:
        kind, tier, rate = next(iter(signatures))
        calculation.consumption_type = kind
        calculation.applied_tier = tier
        calculation.consumption_rate_or_unit = rate
    else:
        calculation.consumption_type = "mixed"
        calculation.applied_tier = None
        calculation.consumption_rate_or_unit = Decimal("0.00")


@transaction.atomic
def correct_posted_return(*, return_id, changes, reason, actor_id, request_key, force_line_ids=(), previous_line_values=None):
    """Correct posted return lines and write compensating stock and ledger entries."""
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ValidationError("سبب التصحيح مطلوب وبحد أقصى 500 حرف.")
    if not isinstance(request_key, str) or not request_key.strip() or len(request_key) > 50 or request_key != request_key.strip():
        raise ValidationError("مفتاح التصحيح مطلوب وبحد أقصى 50 حرفًا دون مسافات محيطة.")
    # Bound the request before hashing or acquiring database locks. The same limit
    # is enforced by full validation after the posted rows have been locked.
    if not isinstance(changes, dict) or not changes or len(changes) > 200:
        raise ValidationError("بيانات التصحيح غير صالحة أو تتجاوز 200 صنف.")
    piece_count = 0
    for change in changes.values():
        if isinstance(change, dict) and isinstance(change.get("pieces"), list):
            piece_count += len(change["pieces"])
            if piece_count > 200:
                raise ValidationError("لا يمكن تصحيح أكثر من 200 قطعة في العملية الواحدة.")
    try:
        payload_hash = hashlib.sha256(json.dumps(
            {"changes": changes, "reason": reason.strip(), "actor_id": actor_id},
            sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        raise ValidationError("بيانات التصحيح غير قابلة للمعالجة.")
    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    prior = AuditLog.objects.filter(entity_type="return", entity_id=return_id,
        action="price_corrected", details__request_key=request_key).first()
    if prior:
        if prior.details.get("payload_hash") == payload_hash:
            return header
        raise ValidationError("مفتاح التصحيح مستخدم بالفعل لبيانات مختلفة.")
    if header.status != "posted":
        raise ValidationError("المرتجع غير مرحّل.")
    if header.return_type not in ("sales", "purchase"):
        raise ValidationError("نوع المرتجع غير صالح.")
    lines = {line.pk: line for line in ReturnLine.objects.select_for_update()
             .filter(return_header=header).order_by("pk")}
    previous_line_values = previous_line_values or {}
    normalized = validate_correction({k: (v.requested_quantity, v.accepted_quantity,
        v.rejected_quantity, v.original_unit_price) for k, v in lines.items()}, changes)
    # Supplier quantity changes require explicit allocation of source customer pieces.
    # The quantity-only endpoint cannot safely infer which pieces to add or release.
    if header.return_type == "purchase" and any(
        (values["accepted_quantity"] != lines[line_id].accepted_quantity
         or values["rejected_quantity"] != lines[line_id].rejected_quantity)
        and not values.get("pieces") and line_id not in force_line_ids
        for line_id, values in normalized.items()
    ):
        raise ValidationError("تصحيح كميات مرتجع المورد يتطلب تحديد قطع العميل المصدر؛ استخدم تصحيح السعر فقط حاليًا.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM return_settlements WHERE return_id = %s", [return_id])
        if cursor.fetchone():
            raise ValidationError("لا يمكن تصحيح السعر أو الكمية لمرتجع له سند تسوية. راجع التسوية أولاً.")
    if ReturnLine.objects.filter(source_customer_return_line__return_header=header).exclude(
            return_header__status__in=("cancelled", "rejected", "reversed")).exists():
        raise ValidationError("راجع مرتجعات المورد التابعة أو المحجوزة قبل تصحيح المرتجع.")
    AuditLog.objects.create(entity_type="return", entity_id=return_id,
        action="correction_started", details={"request_key": request_key, "actor_id": actor_id,
        "reason": reason.strip(), "line_ids": list(normalized)})
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('aht_rms.correction_key', true)")
        previous_correction_key = cursor.fetchone()[0] or ""
        cursor.execute("SELECT set_config('aht_rms.correction_key', %s, true)", [request_key])
    if header.return_type == "purchase":
        source_ids = sorted({lines[k].source_customer_return_line_id for k in normalized if lines[k].source_customer_return_line_id})
        list(ReturnLine.objects.select_for_update().filter(pk__in=source_ids).order_by("pk"))
        # Match the reservation trigger's advisory-lock-before-piece-lock order.
        # Acquire keys individually in stable order to avoid opposite-order deadlocks.
        customer_piece_ids = list(ReturnPieceDetail.objects.filter(
            return_line_id__in=source_ids
        ).order_by("pk").values_list("pk", flat=True))
        with connection.cursor() as cursor:
            for customer_piece_id in customer_piece_ids:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [customer_piece_id])
        list(ReturnPieceDetail.objects.select_for_update().filter(
            pk__in=customer_piece_ids
        ).order_by("pk"))
    party = Customer.objects.select_for_update().get(pk=header.customer_id) if header.return_type == "sales" else Supplier.objects.select_for_update().get(pk=header.supplier_id)
    ledger = CustomerBalanceTransaction if header.return_type == "sales" else SupplierBalanceTransaction
    field = "customer" if header.return_type == "sales" else "supplier"
    Warehouse.objects.select_for_update().get(pk=header.warehouse_id)
    stock_deltas = {}
    delta = Decimal("0.00")
    snapshots = []
    for line_id, values in normalized.items():
        line = lines[line_id]
        price = values["original_unit_price"]
        previous = previous_line_values.get(line_id, {})
        old_quantity = previous.get("accepted_quantity", line.accepted_quantity)
        old_rejected = previous.get("rejected_quantity", line.rejected_quantity)
        old_reason = previous.get("rejection_reason", line.rejection_reason)
        new_quantity = values["accepted_quantity"]
        new_rejected = values["rejected_quantity"]
        new_reason = ((values.get("rejection_reason", line.rejection_reason) or "").strip() or None) if new_rejected else None
        if new_rejected and not new_reason:
            raise ValidationError("يجب تسجيل سبب رفض الكمية المرفوضة.")
        piece_changes = values.get("pieces", [])
        if ((price, new_quantity, new_rejected, new_reason) == (
                line.original_unit_price, old_quantity, old_rejected, old_reason
            ) and not piece_changes and line_id not in force_line_ids):
            continue
        # A reason-only edit must never recalculate historical consumption using
        # a policy that may have changed since the return was posted.
        if ((price, new_quantity, new_rejected) == (line.original_unit_price, old_quantity, old_rejected)
                and not piece_changes and line_id not in force_line_ids):
            historical_calculation = ReturnCalculation.objects.select_for_update().filter(
                return_line=line).first()
            if header.return_type == "sales":
                if historical_calculation is None:
                    raise ValidationError("نتيجة الحساب الأصلية غير موجودة.")
                historical_due = historical_calculation.customer_due
            else:
                historical_due = supplier_corrected_amounts(
                    quantity=old_quantity, price=price, calculation=historical_calculation)[2]
            line.rejection_reason = new_reason
            line.save(update_fields=["rejection_reason"])
            snapshots.append({
                "line_id": line_id, "old_price": str(price), "new_price": str(price),
                "old_quantity": str(old_quantity), "new_quantity": str(old_quantity),
                "old_rejected": str(new_rejected), "new_rejected": str(new_rejected),
                "old_rejection_reason": old_reason, "new_rejection_reason": new_reason,
                "old_due": str(historical_due), "new_due": str(historical_due),
            })
            continue
        quantity_delta = new_quantity - old_quantity
        if quantity_delta:
            if header.return_type == "sales" and (
                line.original_unit_cost is None
                or not line.original_unit_cost.is_finite()
                or line.original_unit_cost < 0
            ):
                raise ValidationError(
                    "لا يمكن تصحيح كمية مرتجع العميل دون تكلفة مخزون أصلية صالحة للصنف."
                )
            if (ReturnPieceDetail.objects.filter(return_line=line).exists()
                    and not piece_changes and line_id not in force_line_ids):
                raise ValidationError("تصحيح كمية الأصناف المسلسلة يتطلب تعديل فحص القطع أولاً.")
            if header.return_type == "purchase":
                if not line.source_customer_return_line_id:
                    raise ValidationError("مصدر مرتجع المورد غير موجود.")
                source = ReturnLine.objects.select_for_update().select_related("return_header", "item").get(pk=line.source_customer_return_line_id)
                if (source.original_unit_cost is None
                        or not source.original_unit_cost.is_finite()
                        or source.original_unit_cost < 0):
                    raise ValidationError(
                        "لا يمكن تصحيح كمية مرتجع المورد دون تكلفة مخزون أصلية صالحة من مرتجع العميل."
                    )
                eligible = supplier_source_quantity(source, header.supplier_id)
                other_used = ReturnLine.objects.filter(source_customer_return_line_id=source.pk, return_header__return_type="purchase", return_header__supplier_id=header.supplier_id, return_header__status="posted").exclude(pk=line.pk).aggregate(total=Sum("accepted_quantity"))["total"] or Decimal("0")
                if new_quantity + other_used > eligible:
                    raise ValidationError("الكمية المصححة تتجاوز قطع العميل المتاحة لهذا المورد.")
            stock_deltas[line.item_id] = stock_deltas.get(line.item_id, Decimal("0")) + quantity_delta
        calc = ReturnCalculation.objects.select_for_update().filter(return_line=line).first()
        if header.return_type == "sales" and not calc:
            raise ValidationError("نتيجة الحساب الأصلية غير موجودة.")
        if (header.return_type == "sales" and old_quantity == 0 and new_quantity > 0
                and not piece_changes and line_id not in force_line_ids):
            restore_zero_quantity_policy(line=line, calculation=calc)
        all_pieces = list(ReturnPieceDetail.objects.select_for_update().filter(
            return_line=line).order_by("pk"))
        pieces = [piece for piece in all_pieces if piece.inspection_status == "accepted"]
        if all_pieces:
            rejected_pieces = [piece for piece in all_pieces if piece.inspection_status == "rejected"]
            pending_pieces = [piece for piece in all_pieces if piece.inspection_status == "pending"]
            if pending_pieces:
                raise ValidationError("لا يمكن تصحيح سطر يحتوي على قطع لم يكتمل فحصها.")
            if Decimal(len(all_pieces)) != line.requested_quantity:
                raise ValidationError("عدد سجلات القطع لا يطابق الكمية المطلوبة في السطر.")
            expected_accepted = new_quantity if line_id in force_line_ids else line.accepted_quantity
            expected_rejected = new_rejected if line_id in force_line_ids else line.rejected_quantity
            if Decimal(len(pieces)) != expected_accepted:
                raise ValidationError(
                    f"عدد القطع المقبولة ({len(pieces)}) لا يطابق الكمية المقبولة ({expected_accepted}) في السطر."
                )
            if Decimal(len(rejected_pieces)) != expected_rejected:
                raise ValidationError(
                    f"عدد القطع المرفوضة ({len(rejected_pieces)}) لا يطابق الكمية المرفوضة ({expected_rejected}) في السطر."
                )
            if any(not (piece.rejection_reason or "").strip() for piece in rejected_pieces):
                raise ValidationError("يوجد قطعة مرفوضة دون سبب رفض مسجل.")
        if header.return_type == "purchase" and all_pieces:
            source_ids = [piece.source_customer_piece_id for piece in all_pieces]
            if (not line.source_customer_return_line_id or any(pk is None for pk in source_ids)
                    or len(source_ids) != len(set(source_ids))):
                raise ValidationError("Invalid or duplicate supplier piece source mapping.")
            source = ReturnLine.objects.select_related("return_header").get(pk=line.source_customer_return_line_id)
            if (source.return_header.return_type != "sales" or source.return_header.status != "posted"
                    or source.item_id != line.item_id or source.return_header.warehouse_id != header.warehouse_id):
                raise ValidationError("Supplier return source item or warehouse mismatch.")
            # Lock original customer pieces so concurrent customer corrections cannot
            # invalidate an accepted supplier allocation while this transaction is prepared.
            locked_sources = list(ReturnPieceDetail.objects.select_for_update().filter(
                pk__in=source_ids, return_line=source, supplier_id=header.supplier_id
            ).order_by("pk"))
            if {piece.pk for piece in locked_sources} != set(source_ids):
                raise ValidationError("قطع المورد لا تطابق مصدر مرتجع العميل.")
            source_by_id = {piece.pk: piece for piece in locked_sources}
            if any(piece.inspection_status == "accepted"
                   and source_by_id[piece.source_customer_piece_id].inspection_status != "accepted"
                   for piece in all_pieces):
                raise ValidationError("لا يمكن اعتماد قطعة مورد إذا كانت قطعة العميل المصدر غير مقبولة.")
        piece_audit = []
        newly_accepted = set()
        recalculated_piece_ids = set()
        if piece_changes:
            if not all_pieces:
                raise ValidationError("لا توجد سجلات قطع في هذا السطر. تصحيح القطع يتطلب قطعًا مسجلة ومصدرًا صالحًا لمرتجع المورد.")
            by_id = {piece.pk: piece for piece in all_pieces}
            for entry in piece_changes:
                piece = by_id.get(entry["id"])
                if piece is None:
                    raise ValidationError("قطعة التصحيح لا تتبع السطر.")
                old_status, old_reason = piece.inspection_status, piece.rejection_reason
                old_source_id = piece.source_customer_piece_id
                old_code = piece.piece_code
                new_code = entry.get("piece_code", old_code)
                old_production_date = piece.production_date
                raw_production_date = entry.get("production_date", old_production_date)
                new_production_date = date.fromisoformat(raw_production_date) if isinstance(raw_production_date, str) else raw_production_date
                if new_production_date != old_production_date:
                    if header.return_type != "sales":
                        raise ValidationError("تاريخ قطعة المورد مرتبط بمصدر مرتجع العميل.")
                    if new_production_date and new_production_date > header.request_date:
                        raise ValidationError("تاريخ الإنتاج لا يمكن أن يكون بعد تاريخ المرتجع.")
                    if piece.consumption_date_basis == "production" and entry["status"] == "accepted" and new_production_date is None:
                        raise ValidationError("تاريخ الإنتاج مطلوب للقطعة المقبولة عند احتساب الاستهلاك بتاريخ الإنتاج.")
                if new_code != old_code:
                    if (not re.fullmatch(r"[0-9]{2}-[0-9]{2}-[0-9]{6}", new_code)
                            or new_code[:5] != header.request_date.strftime("%y-%m")):
                        raise ValidationError("كود القطعة المصحح يجب أن يطابق شهر المرتجع.")
                    if ReturnPieceDetail.objects.filter(piece_code=new_code).exclude(pk=piece.pk).exists():
                        raise ValidationError("كود القطعة مستخدم بالفعل.")
                old_consumption_amount = piece.consumption_amount
                old_elapsed_months = piece.elapsed_months
                old_consumption_type = piece.consumption_type
                old_consumption_rate_snapshot = piece.consumption_rate_snapshot
                old_manual_reason = piece.manual_reason
                new_source_id = entry.get("source_customer_piece_id", old_source_id)
                if "source_customer_piece_id" in entry:
                    if header.return_type != "purchase" or old_status != "rejected" or entry["status"] != "rejected":
                        raise ValidationError("تغيير المصدر متاح فقط لقطعة مورد مرفوضة وتظل مرفوضة أثناء تغيير المصدر.")
                    if any(other.pk != piece.pk and other.source_customer_piece_id == new_source_id for other in all_pieces):
                        raise ValidationError("قطعة العميل المصدر مرتبطة بالفعل بقطعة أخرى في السطر.")
                new_status = entry["status"]
                if (piece.consumption_date_basis == "production"
                        and new_status == "accepted" and new_production_date is None):
                    raise ValidationError("تاريخ الإنتاج مطلوب للقطعة المقبولة عند احتساب الاستهلاك بتاريخ الإنتاج.")
                new_piece_reason = entry["reason"].strip() or None
                recalculated_values = None
                if (
                    new_production_date != old_production_date
                    and piece.consumption_date_basis == "production"
                    and new_status == "accepted"
                ):
                    if not calc or not calc.policy_rule_id or not calc.calculation_date:
                        raise ValidationError("لا توجد لقطة سياسة وتاريخ حساب تاريخيان لإعادة احتساب استهلاك القطعة.")
                    elapsed = _months_elapsed(new_production_date, calc.calculation_date)
                    if elapsed > 12:
                        raw_amount = entry.get("manual_consumption_amount")
                        manual_reason = entry.get("manual_reason")
                        try:
                            if isinstance(raw_amount, bool) or raw_amount is None:
                                raise ValueError()
                            amount = Decimal(str(raw_amount))
                            if not amount.is_finite() or amount < 0 or amount != amount.quantize(PRICE):
                                raise ValueError()
                            amount = amount.quantize(PRICE)
                        except (InvalidOperation, TypeError, ValueError):
                            raise ValidationError("تغيير تاريخ الإنتاج إلى أكثر من 12 شهرًا يتطلب استهلاكًا يدويًا صحيحًا.")
                        if (
                            amount > price
                            or not isinstance(manual_reason, str)
                            or not manual_reason.strip()
                            or len(manual_reason.strip()) > 500
                        ):
                            raise ValidationError("الاستهلاك اليدوي وسببه مطلوبان وبقيمة لا تتجاوز سعر القطعة.")
                        recalculated_values = {
                            "elapsed_months": elapsed, "consumption_type": "manual",
                            "consumption_amount": amount, "consumption_rate_snapshot": None,
                            "manual_reason": manual_reason.strip(),
                        }
                    else:
                        tier_number = min(12, max(1, elapsed))
                        tier = ItemConsumptionTier.objects.filter(
                            rule_id=calc.policy_rule_id, month_number=tier_number
                        ).first()
                        if not tier:
                            raise ValidationError(f"لا توجد شريحة استهلاك تاريخية للشهر {tier_number}.")
                        amount = (
                            money(price * tier.value / Decimal("100"))
                            if tier.value_type == "percent"
                            else min(money(tier.value), money(price))
                        )
                        recalculated_values = {
                            "elapsed_months": elapsed, "consumption_type": tier.value_type,
                            "consumption_amount": amount, "consumption_rate_snapshot": tier.value,
                            "manual_reason": None,
                        }
                    recalculated_piece_ids.add(piece.pk)
                if old_status == new_status and old_reason == new_piece_reason and old_source_id == new_source_id and old_code == new_code and old_production_date == new_production_date and recalculated_values is None:
                    continue
                if header.return_type == "purchase":
                    if not line.source_customer_return_line_id or not new_source_id:
                        raise ValidationError("مصدر قطعة المورد غير صالح.")
                    if new_source_id != old_source_id:
                        source = ReturnLine.objects.get(pk=line.source_customer_return_line_id)
                        if not available_supplier_source_pieces(source, header.supplier_id, exclude_line_id=line.pk).filter(pk=new_source_id).exists():
                            raise ValidationError("قطعة العميل المصدر البديلة غير متاحة لهذا المورد.")
                    if new_status == "accepted" and old_status != "accepted":
                        source = ReturnLine.objects.get(pk=line.source_customer_return_line_id)
                        if not available_supplier_source_pieces(source, header.supplier_id, exclude_line_id=line.pk).filter(pk=new_source_id).exists():
                            raise ValidationError("قطعة العميل المصدر لم تعد متاحة لهذا المورد.")
                elif new_status == "accepted" and old_status != "accepted":
                    if recalculated_values is None and (
                        piece.consumption_type not in ("manual", "percent", "fixed")
                        or piece.consumption_amount is None
                    ):
                        raise ValidationError("القطعة لا تحتوي على لقطة استهلاك تاريخية؛ لا يمكن إعادة قبولها تلقائيًا.")
                    newly_accepted.add(piece.pk)
                piece.inspection_status = new_status
                piece.piece_code = new_code
                piece.production_date = new_production_date
                piece.rejection_reason = new_piece_reason
                piece.source_customer_piece_id = new_source_id
                update_fields = ["inspection_status", "rejection_reason", "piece_code", "production_date"]
                if new_source_id != old_source_id:
                    update_fields.append("source_customer_piece")
                if recalculated_values is not None:
                    for piece_field, value in recalculated_values.items():
                        setattr(piece, piece_field, value)
                    update_fields.extend(recalculated_values)
                piece.save(update_fields=list(dict.fromkeys(update_fields)))
                piece_audit.append({"id": piece.pk, "old_piece_code": old_code, "new_piece_code": new_code,
                                    "old_production_date": str(old_production_date) if old_production_date else None,
                                    "new_production_date": str(new_production_date) if new_production_date else None,
                                    "old_source_customer_piece_id": old_source_id,
                                    "source_customer_piece_id": piece.source_customer_piece_id,
                                    "old_status": old_status, "new_status": new_status,
                                    "old_reason": old_reason, "new_reason": new_piece_reason,
                                    "old_elapsed_months": old_elapsed_months,
                                    "new_elapsed_months": piece.elapsed_months,
                                    "old_consumption_type": old_consumption_type,
                                    "new_consumption_type": piece.consumption_type,
                                    "old_consumption_rate_snapshot": str(old_consumption_rate_snapshot) if old_consumption_rate_snapshot is not None else None,
                                    "new_consumption_rate_snapshot": str(piece.consumption_rate_snapshot) if piece.consumption_rate_snapshot is not None else None,
                                    "old_consumption_amount": str(old_consumption_amount) if old_consumption_amount is not None else None,
                                    "consumption_amount_at_status_update": str(piece.consumption_amount) if piece.consumption_amount is not None else None,
                                    "old_manual_reason": old_manual_reason, "new_manual_reason": piece.manual_reason})
            pieces = [piece for piece in all_pieces if piece.inspection_status == "accepted"]
            rejected_pieces = [piece for piece in all_pieces if piece.inspection_status == "rejected"]
            if Decimal(len(pieces)) != new_quantity or Decimal(len(rejected_pieces)) != new_rejected:
                raise ValidationError("كميات السطر المصححة لا تطابق حالات القطع.")
            if any(not (piece.rejection_reason or "").strip() for piece in rejected_pieces):
                raise ValidationError("يوجد قطعة مرفوضة دون سبب رفض مسجل.")
            # The line summary is derived from the audited piece rows, never from
            # a client-supplied aggregate that could contradict those rows.
            new_reason = ("؛ ".join((piece.rejection_reason or "").strip()
                                     for piece in rejected_pieces) or None)
            if new_reason and len(new_reason) > 500:
                raise ValidationError(
                    "مجموع أسباب رفض القطع يتجاوز 500 حرف. اختصر الأسباب قبل حفظ التصحيح حتى لا تُفقد بيانات."
                )
        elif all_pieces and (Decimal(len(pieces)) != new_quantity or Decimal(len(rejected_pieces)) != new_rejected):
            raise ValidationError("كميات السطر لا تطابق حالات القطع.")
        for piece in pieces:
            if piece.pk in newly_accepted and piece.pk not in recalculated_piece_ids:
                piece.consumption_amount = corrected_piece_consumption(piece=piece, price=price, calculation=calc)
                piece.save(update_fields=["consumption_amount"])
        if (not piece_audit
                and (price, new_quantity, new_rejected, new_reason) == (
                    line.original_unit_price, old_quantity, old_rejected, old_reason
                )
                and line_id not in force_line_ids):
            continue
        price_changed = price != line.original_unit_price
        if header.return_type == "purchase":
            gross, consumption, due = supplier_corrected_amounts(
                quantity=new_quantity, price=price, calculation=calc)
        elif all_pieces and not pieces:
            gross, consumption, due = Decimal("0.00"), Decimal("0.00"), Decimal("0.00")
        else:
            gross, consumption, due = corrected_price_amounts(quantity=new_quantity,
                price=price, calculation=calc, pieces=pieces, original_price=line.original_unit_price)
        old_due = calc.customer_due if calc else money(old_quantity * line.original_unit_price)
        delta += due - old_due
        snapshots.append({"piece_changes": piece_audit, "line_id": line_id, "old_price": str(line.original_unit_price),
            "new_price": str(price), "old_quantity": str(old_quantity), "new_quantity": str(new_quantity), "old_rejected": str(old_rejected), "new_rejected": str(new_rejected), "old_rejection_reason": old_reason, "new_rejection_reason": new_reason, "old_due": str(old_due), "new_due": str(due)})
        line.original_unit_price = price
        line.accepted_quantity = new_quantity
        line.rejected_quantity = new_rejected
        line.rejection_reason = new_reason
        line.save(update_fields=["original_unit_price", "accepted_quantity", "rejected_quantity", "rejection_reason"])
        # Supplier returns have a zero-consumption snapshot and must never
        # enter customer warranty-policy recalculation, even on price changes.
        if calc and header.return_type != "purchase":
            audited_piece_ids = {entry["id"] for entry in piece_audit}
            for piece in pieces if price_changed else ():
                previous_amount = piece.consumption_amount
                piece.consumption_amount = corrected_piece_consumption(
                    piece=piece, price=price, calculation=calc)
                piece.save(update_fields=["consumption_amount"])
                if piece.pk not in audited_piece_ids:
                    piece_audit.append({
                        "id": piece.pk, "old_piece_code": piece.piece_code,
                        "new_piece_code": piece.piece_code,
                        "old_source_customer_piece_id": piece.source_customer_piece_id,
                        "source_customer_piece_id": piece.source_customer_piece_id,
                        "old_status": piece.inspection_status, "new_status": piece.inspection_status,
                        "old_reason": piece.rejection_reason, "new_reason": piece.rejection_reason,
                        "old_consumption_amount": str(previous_amount) if previous_amount is not None else None,
                        "consumption_amount_at_status_update": str(previous_amount) if previous_amount is not None else None,
                    })
            if all_pieces and pieces:
                corrected_piece_policy_metadata(pieces, calc, all_pieces)
            calc.accepted_gross, calc.consumption_amount, calc.customer_due = gross, consumption, due
            if calc.consumption_type == "manual":
                manual_reasons = sorted({
                    piece.manual_reason.strip()
                    for piece in pieces
                    if piece.consumption_type == "manual" and piece.manual_reason and piece.manual_reason.strip()
                })
                if manual_reasons:
                    calc.manual_reason = "؛ ".join(manual_reasons)
            else:
                calc.manual_reason = None
            calc.save(update_fields=["policy_rule_id", "applied_tier", "consumption_type", "consumption_rate_or_unit", "accepted_gross", "consumption_amount", "customer_due", "manual_reason"])
        if calc and header.return_type == "purchase":
            calc.accepted_gross, calc.consumption_amount, calc.customer_due = gross, consumption, due
            calc.save(update_fields=["accepted_gross", "consumption_amount", "customer_due"])
        if piece_audit:
            final_piece_amounts = {piece.pk: piece.consumption_amount for piece in all_pieces}
            for audited_piece in piece_audit:
                final_amount = final_piece_amounts.get(audited_piece["id"])
                audited_piece["final_consumption_amount"] = (
                    str(final_amount) if final_amount is not None else None
                )
    if not snapshots:
        raise ValidationError("لم تتغير أي بيانات.")
    stock_ids = []
    stock_balances = {}
    for item_id, quantity_delta in sorted(stock_deltas.items()):
        # Validate the net change across all lines of the same item, not each line
        # against the original balance independently.
        # Lock the movement rows used for the balance snapshot before validating
        # the correction. The warehouse row is already locked above; locking the
        # contributing rows also prevents concurrent corrections/reversals from
        # changing the snapshot while this transaction is being prepared.
        locked_movements = list(StockMovement.objects.select_for_update().filter(
            warehouse_id=header.warehouse_id, item_id=item_id
        ).order_by("pk").only("id", "quantity", "direction"))
        current_stock = sum(
            (movement.quantity * movement.direction for movement in locked_movements),
            Decimal("0"),
        )
        corrected_stock_delta(return_type=header.return_type, old_quantity=Decimal("0"),
            new_quantity=quantity_delta, current_stock=current_stock)
        stock_balances[item_id] = current_stock
    # Preserve each line's historical unit cost, but post inbound adjustments first.
    # A net-zero exchange must not temporarily drive stock below zero.
    stock_snapshots = order_stock_corrections(snapshots, header.return_type)
    for snapshot in stock_snapshots:
        quantity_delta = Decimal(snapshot["new_quantity"]) - Decimal(snapshot["old_quantity"])
        if not quantity_delta:
            continue
        line = lines[snapshot["line_id"]]
        signed = quantity_delta if header.return_type == "sales" else -quantity_delta
        next_balance = stock_balances[line.item_id] + signed
        if next_balance < 0 or next_balance >= Decimal("100000000000"):
            raise ValidationError("الرصيد المرحلي للمخزون خارج الحدود المسموحة أثناء التصحيح.")
        stock_balances[line.item_id] = next_balance
        movement = StockMovement.objects.create(
            warehouse_id=header.warehouse_id, item_id=line.item_id, return_header=header,
            movement_type="adjustment", quantity=abs(signed), direction=1 if signed > 0 else -1,
            unit_cost=line.source_customer_return_line.original_unit_cost
                if header.return_type == "purchase" else line.original_unit_cost,
            reference_no=header.return_no,
            idempotency_key=f"correction:{header.pk}:{request_key}:stock:{line.pk}")
        stock_ids.append(movement.pk)
    if not delta.is_finite() or abs(delta) >= Decimal("1000000000000"):
        raise ValidationError("فرق التصحيح يتجاوز الحد المالي المسموح.")
    if (header.return_type == "purchase" and delta < 0
            and supplier_available_credit(supplier_id=party.pk) + delta < 0):
        raise ValidationError("تصحيح مرتجع المورد يتجاوز الرصيد المتاح بعد التسويات؛ راجع التسوية أولًا.")
    if delta:
        ledger.objects.create(**{field: party, "return_header": header,
            "transaction_type": "adjustment", "amount": abs(delta),
            "direction": 1 if delta > 0 else -1,
            "reference_no": header.return_no, "notes": reason.strip(),
            "idempotency_key": f"correction:{header.pk}:{request_key}"})
    AuditLog.objects.create(entity_type="return", entity_id=header.pk,
        action="price_corrected", details={"request_key": request_key, "payload_hash": payload_hash, "actor_id": actor_id,
        "reason": reason.strip(), "delta": str(delta), "stock_ids": stock_ids, "lines": snapshots})
    # Restore the caller's transaction-local authorization, including when this
    # atomic service is invoked inside another correction transaction/savepoint.
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('aht_rms.correction_key', %s, true)",
                       [previous_correction_key])
    return header



def _new_piece_code(request_date):
    period = request_date.strftime("%y-%m")
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO return_piece_code_sequences(period,last_number) VALUES (%s,1)
               ON CONFLICT(period) DO UPDATE
               SET last_number=return_piece_code_sequences.last_number+1
               WHERE return_piece_code_sequences.last_number < 999999
               RETURNING last_number""",
            [period],
        )
        row = cursor.fetchone()
    if not row:
        raise ValidationError("تم استنفاد أكواد القطع لهذا الشهر.")
    return f"{period}-{row[0]:06d}"


def _new_sales_piece_snapshot(*, line, calculation, status, production_date,
                              date_basis, manual_amount=None, manual_reason=None):
    if status != "accepted":
        return {
            "consumption_date_basis": date_basis, "elapsed_months": None,
            "consumption_type": None, "consumption_amount": None,
            "consumption_rate_snapshot": None, "manual_reason": None,
        }
    if not calculation:
        raise ValidationError("نتيجة الحساب الأصلية غير موجودة للقطعة الجديدة.")
    start_date = production_date if date_basis == "production" else calculation.invoice_date_snapshot
    if not start_date:
        raise ValidationError("تاريخ بداية الاستهلاك غير متاح للقطعة الجديدة.")
    if start_date > calculation.calculation_date:
        raise ValidationError("تاريخ بداية الاستهلاك لا يمكن أن يكون بعد تاريخ الحساب.")
    if date_basis == "production" and production_date is None:
        raise ValidationError("تاريخ الإنتاج مطلوب عند اختيار تاريخ الإنتاج أساسًا للاستهلاك.")
    elapsed = _months_elapsed(start_date, calculation.calculation_date)
    if calculation.policy_rule_id is None:
        return {
            "consumption_date_basis": date_basis, "elapsed_months": elapsed,
            "consumption_type": "fixed", "consumption_amount": Decimal("0.00"),
            "consumption_rate_snapshot": Decimal("0.0000"), "manual_reason": None,
        }
    if elapsed > 12:
        try:
            if isinstance(manual_amount, bool) or manual_amount is None:
                raise ValueError()
            amount = Decimal(str(manual_amount))
            if not amount.is_finite() or amount < 0 or amount != amount.quantize(PRICE):
                raise ValueError()
            amount = amount.quantize(PRICE)
        except (InvalidOperation, TypeError, ValueError):
            raise ValidationError("القطعة المقبولة بعد 12 شهرًا تتطلب قيمة استهلاك يدوي صحيحة.")
        if (amount > line.original_unit_price or not isinstance(manual_reason, str)
                or not manual_reason.strip() or len(manual_reason.strip()) > 500):
            raise ValidationError("قيمة وسبب الاستهلاك اليدوي مطلوبان ولا تتجاوز القيمة سعر القطعة.")
        return {
            "consumption_date_basis": date_basis, "elapsed_months": elapsed,
            "consumption_type": "manual", "consumption_amount": amount,
            "consumption_rate_snapshot": None, "manual_reason": manual_reason.strip(),
        }
    tier_number = min(12, max(1, elapsed))
    tier = ItemConsumptionTier.objects.filter(
        rule_id=calculation.policy_rule_id, month_number=tier_number
    ).first()
    if not tier:
        raise ValidationError(f"لا توجد شريحة استهلاك تاريخية للشهر {tier_number}.")
    amount = (
        money(line.original_unit_price * tier.value / Decimal("100"))
        if tier.value_type == "percent"
        else min(money(tier.value), money(line.original_unit_price))
    )
    return {
        "consumption_date_basis": date_basis, "elapsed_months": elapsed,
        "consumption_type": tier.value_type, "consumption_amount": amount,
        "consumption_rate_snapshot": tier.value, "manual_reason": None,
    }


@transaction.atomic
def correct_posted_return_piece_set(*, return_id, changes, reason, actor_id, request_key):
    """Add/remove serialized pieces atomically, then reconcile posted stock and balances."""
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ValidationError("سبب التصحيح مطلوب وبحد أقصى 500 حرف.")
    if not isinstance(request_key, str) or not request_key.strip() or len(request_key) > 50 or request_key != request_key.strip():
        raise ValidationError("مفتاح التصحيح مطلوب وبحد أقصى 50 حرفًا دون مسافات محيطة.")
    if not isinstance(changes, dict) or not changes or len(changes) > 200:
        raise ValidationError("بيانات تصحيح القطع غير صالحة.")
    try:
        payload_hash = hashlib.sha256(json.dumps(
            {"changes": changes, "reason": reason.strip(), "actor_id": actor_id},
            sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        raise ValidationError("بيانات تصحيح القطع غير قابلة للمعالجة.")

    header = ReturnHeader.objects.select_for_update().get(pk=return_id)
    prior = AuditLog.objects.filter(
        entity_type="return", entity_id=return_id,
        action="piece_set_corrected", details__request_key=request_key,
    ).first()
    if prior:
        if prior.details.get("payload_hash") == payload_hash:
            return header
        raise ValidationError("مفتاح التصحيح مستخدم بالفعل لبيانات مختلفة.")
    if AuditLog.objects.filter(
        entity_type="return", entity_id=return_id,
        action="price_corrected", details__request_key=request_key,
    ).exists():
        raise ValidationError("مفتاح التصحيح مستخدم بالفعل في تصحيح سابق من نوع آخر.")
    if header.status != "posted" or header.return_type not in ("sales", "purchase"):
        raise ValidationError("تصحيح القطع متاح للمرتجعات المرحّلة فقط.")
    lines = {
        line.pk: line for line in ReturnLine.objects.select_for_update()
        .filter(return_header=header).order_by("pk")
    }
    normalized_ops = {}
    line_ids = []
    total_ops = 0
    for raw_line_id, operation in changes.items():
        try:
            line_id = int(raw_line_id)
        except (TypeError, ValueError):
            raise ValidationError("معرّف سطر التصحيح غير صالح.")
        if line_id not in lines or not isinstance(operation, dict) or set(operation) - {
            "add_pieces", "delete_piece_ids", "original_unit_price"
        }:
            raise ValidationError("بيانات عمليات القطع غير صالحة.")
        additions = operation.get("add_pieces", [])
        deletions = operation.get("delete_piece_ids", [])
        if not isinstance(additions, list) or not isinstance(deletions, list):
            raise ValidationError("قوائم إضافة وحذف القطع غير صالحة.")
        if len(additions) + len(deletions) == 0:
            raise ValidationError("يجب تحديد قطع للإضافة أو الحذف.")
        total_ops += len(additions) + len(deletions)
        if total_ops > 200:
            raise ValidationError("لا يمكن إضافة أو حذف أكثر من 200 قطعة في العملية الواحدة.")
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in deletions
        ) or len(set(deletions)) != len(deletions):
            raise ValidationError("معرّفات القطع المطلوب حذفها غير صالحة أو مكررة.")
        normalized_ops[line_id] = {
            "add_pieces": additions, "delete_piece_ids": deletions,
            "original_unit_price": operation.get("original_unit_price", lines[line_id].original_unit_price),
        }
        line_ids.append(line_id)

    delete_ids = [piece_id for op in normalized_ops.values() for piece_id in op["delete_piece_ids"]]
    source_ids_to_lock = []
    if header.return_type == "purchase":
        source_line_ids = sorted({
            lines[line_id].source_customer_return_line_id
            for line_id in normalized_ops if lines[line_id].source_customer_return_line_id
        })
        source_ids_to_lock = list(ReturnPieceDetail.objects.filter(
            return_line_id__in=source_line_ids
        ).values_list("pk", flat=True))
        for op in normalized_ops.values():
            for raw in op["add_pieces"]:
                if not isinstance(raw, dict):
                    raise ValidationError("بيانات القطعة الجديدة غير صالحة.")
                source_id = raw.get("source_customer_piece_id")
                if source_id is not None:
                    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id <= 0:
                        raise ValidationError("معرّف قطعة العميل المصدر غير صالح.")
                    source_ids_to_lock.append(source_id)
    advisory_ids = sorted(set(delete_ids + source_ids_to_lock))
    if advisory_ids:
        with connection.cursor() as cursor:
            for piece_id in advisory_ids:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [piece_id])
        list(ReturnPieceDetail.objects.select_for_update().filter(pk__in=advisory_ids).order_by("pk"))
    if header.return_type == "sales" and delete_ids:
        if ReturnPieceDetail.objects.filter(source_customer_piece_id__in=delete_ids).exists():
            raise ValidationError("لا يمكن حذف قطعة عميل مرتبطة بقطعة مرتجع مورد؛ راجع تخصيصات المورد أولاً.")

    AuditLog.objects.create(
        entity_type="return", entity_id=return_id, action="correction_started",
        details={"request_key": request_key, "actor_id": actor_id,
                 "reason": reason.strip(), "line_ids": line_ids,
                 "piece_set_payload_hash": payload_hash},
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('aht_rms.correction_key', true)")
        previous_key = cursor.fetchone()[0] or ""
        cursor.execute("SELECT set_config('aht_rms.correction_key', %s, true)", [request_key])

    piece_snapshots = []
    financial_changes = {}
    previous_line_values = {}
    for line_id, operation in normalized_ops.items():
        line = lines[line_id]
        current_pieces = list(ReturnPieceDetail.objects.select_for_update()
                              .filter(return_line=line).order_by("pk"))
        by_id = {piece.pk: piece for piece in current_pieces}
        delete_ids = operation["delete_piece_ids"]
        if any(piece_id not in by_id for piece_id in delete_ids):
            raise ValidationError("قطعة الحذف لا تتبع سطر المرتجع المحدد.")
        if len(current_pieces) - len(delete_ids) + len(operation["add_pieces"]) <= 0:
            raise ValidationError("لا يمكن حذف جميع القطع من السطر؛ يجب أن يبقى سطر بقطعة واحدة على الأقل.")

        for piece_id in delete_ids:
            piece = by_id[piece_id]
            if header.return_type == "purchase" and piece.source_customer_piece_id is None:
                raise ValidationError("قطعة مرتجع المورد لا تحتوي على مصدر عميل صالح.")
            piece_snapshots.append({
                "operation": "delete", "line_id": line_id, "piece_id": piece.pk,
                "piece_code": piece.piece_code, "status": piece.inspection_status,
                "reason": piece.rejection_reason, "source_customer_piece_id": piece.source_customer_piece_id,
                "production_date": piece.production_date.isoformat() if piece.production_date else None,
                "consumption_amount": str(piece.consumption_amount) if piece.consumption_amount is not None else None,
            })
            piece.delete()

        calc = ReturnCalculation.objects.select_for_update().filter(return_line=line).first()
        used_source_ids = {
            piece.source_customer_piece_id for piece in current_pieces
            if piece.pk not in delete_ids and piece.source_customer_piece_id is not None
        }
        for raw in operation["add_pieces"]:
            allowed = {
                "status", "reason", "production_date", "consumption_date_basis",
                "manual_consumption_amount", "manual_reason", "source_customer_piece_id", "supplier_id",
            }
            if not isinstance(raw, dict) or set(raw) - allowed or raw.get("status") not in ("accepted", "rejected"):
                raise ValidationError("بيانات القطعة الجديدة غير صالحة.")
            status = raw["status"]
            piece_reason = raw.get("reason", "")
            if not isinstance(piece_reason, str) or len(piece_reason.strip()) > 500:
                raise ValidationError("سبب القطعة الجديدة غير صالح.")
            piece_reason = piece_reason.strip()
            if (status == "rejected" and not piece_reason) or (status == "accepted" and piece_reason):
                raise ValidationError("سبب الرفض مطلوب للقطعة المرفوضة فقط.")
            production_date = raw.get("production_date")
            if production_date is not None:
                try:
                    if not isinstance(production_date, str) or date.fromisoformat(production_date).isoformat() != production_date:
                        raise ValueError()
                    production_date = date.fromisoformat(production_date)
                except (TypeError, ValueError):
                    raise ValidationError("تاريخ إنتاج القطعة الجديدة غير صالح.")
                if production_date > header.request_date:
                    raise ValidationError("تاريخ الإنتاج لا يمكن أن يكون بعد تاريخ المرتجع.")
            supplier_id = raw.get("supplier_id")
            source_piece_id = raw.get("source_customer_piece_id")
            if source_piece_id is not None:
                try:
                    if isinstance(source_piece_id, bool):
                        raise ValueError()
                    source_piece_id = int(source_piece_id)
                    if source_piece_id <= 0:
                        raise ValueError()
                except (TypeError, ValueError):
                    raise ValidationError("معرّف قطعة العميل المصدر غير صالح.")
            if supplier_id is not None:
                try:
                    if isinstance(supplier_id, bool):
                        raise ValueError()
                    supplier_id = int(supplier_id)
                    if supplier_id <= 0:
                        raise ValueError()
                except (TypeError, ValueError):
                    raise ValidationError("معرّف الشركة المسؤولة عن القطعة غير صالح.")
            piece_values = {
                "consumption_date_basis": None, "elapsed_months": None,
                "consumption_type": None, "consumption_amount": None,
                "consumption_rate_snapshot": None, "manual_reason": None,
            }
            if header.return_type == "sales":
                if source_piece_id is not None:
                    raise ValidationError("لا يمكن ربط قطعة مرتجع المبيعات بمصدر قطعة مورد.")
                basis = raw.get("consumption_date_basis", "invoice")
                if basis not in ("invoice", "production"):
                    raise ValidationError("أساس تاريخ الاستهلاك غير صالح.")
                active_supplier_ids = list(ItemSupplierLink.objects.filter(
                    item_id=line.item_id, is_active=True
                ).values_list("supplier_id", flat=True))
                if active_supplier_ids:
                    if supplier_id is None and len(active_supplier_ids) == 1:
                        supplier_id = active_supplier_ids[0]
                    if supplier_id not in active_supplier_ids:
                        raise ValidationError("اختر الشركة المسؤولة عن القطعة الجديدة من الشركات المرتبطة بالصنف.")
                elif supplier_id is not None:
                    raise ValidationError("لا يمكن ربط القطعة بشركة غير مرتبطة بالصنف.")
                if status == "accepted":
                    piece_values = _new_sales_piece_snapshot(
                        line=line, calculation=calc, status=status,
                        production_date=production_date, date_basis=basis,
                        manual_amount=raw.get("manual_consumption_amount"),
                        manual_reason=raw.get("manual_reason"),
                    )
                else:
                    piece_values["consumption_date_basis"] = basis
            else:
                if not line.source_customer_return_line_id or not source_piece_id:
                    raise ValidationError("إضافة قطعة مرتجع مورد تتطلب تحديد قطعة العميل المصدر.")
                if supplier_id not in (None, header.supplier_id):
                    raise ValidationError("الشركة الموردة للقطعة يجب أن تطابق المورد المحدد في المرتجع.")
                source_line = ReturnLine.objects.select_related("return_header").get(
                    pk=line.source_customer_return_line_id
                )
                if (source_line.return_header.return_type != "sales"
                        or source_line.return_header.status != "posted"
                        or source_line.item_id != line.item_id
                        or source_line.return_header.warehouse_id != header.warehouse_id):
                    raise ValidationError("مصدر قطعة المورد لا يطابق الصنف أو المخزن.")
                if source_piece_id in used_source_ids:
                    raise ValidationError("قطعة العميل المصدر مكررة داخل التصحيح.")
                if not available_supplier_source_pieces(
                    source_line, header.supplier_id, exclude_line_id=line.pk
                ).filter(pk=source_piece_id).exists():
                    raise ValidationError("قطعة العميل المصدر غير متاحة لهذا المورد أو سبق تخصيصها.")
                used_source_ids.add(source_piece_id)
                source_piece = ReturnPieceDetail.objects.select_for_update().get(pk=source_piece_id)
                if production_date is not None and production_date != source_piece.production_date:
                    raise ValidationError("تاريخ الإنتاج لا يطابق قطعة العميل المصدر.")
                production_date = source_piece.production_date
                if status == "accepted" and source_piece.inspection_status != "accepted":
                    raise ValidationError("لا يمكن قبول قطعة مورد إذا كانت قطعة العميل المصدر مرفوضة.")
                supplier_id = header.supplier_id
            piece = ReturnPieceDetail.objects.create(
                return_line=line, piece_code=_new_piece_code(header.request_date),
                original_invoice_line_id=line.original_invoice_line_id,
                production_date=production_date, supplier_id=supplier_id,
                inspection_status=status, rejection_reason=piece_reason or None,
                source_customer_piece_id=source_piece_id, **piece_values,
            )
            piece_snapshots.append({
                "operation": "add", "line_id": line_id, "piece_id": piece.pk,
                "piece_code": piece.piece_code, "status": piece.inspection_status,
                "reason": piece.rejection_reason, "source_customer_piece_id": piece.source_customer_piece_id,
                "production_date": piece.production_date.isoformat() if piece.production_date else None,
                "consumption_amount": str(piece.consumption_amount) if piece.consumption_amount is not None else None,
            })

        refreshed_pieces = list(ReturnPieceDetail.objects.filter(return_line=line).order_by("pk"))
        requested = Decimal(len(refreshed_pieces))
        if requested <= 0:
            raise ValidationError("يجب أن يحتوي السطر على قطعة واحدة على الأقل.")
        accepted = sum(piece.inspection_status == "accepted" for piece in refreshed_pieces)
        rejected = sum(piece.inspection_status == "rejected" for piece in refreshed_pieces)
        if any(piece.inspection_status not in ("accepted", "rejected") for piece in refreshed_pieces):
            raise ValidationError("لا يمكن تصحيح سطر يحتوي على قطع غير مكتملة الفحص.")
        reasons = [piece.rejection_reason.strip() for piece in refreshed_pieces
                   if piece.inspection_status == "rejected" and piece.rejection_reason]
        if rejected and len(reasons) != rejected:
            raise ValidationError("كل قطعة مرفوضة يجب أن تحتوي على سبب رفض.")
        combined_reason = "؛ ".join(reasons) or None
        if combined_reason and len(combined_reason) > 500:
            raise ValidationError("إجمالي أسباب رفض القطع يتجاوز 500 حرف.")
        previous_line_values[line_id] = {
            "requested_quantity": line.requested_quantity,
            "accepted_quantity": line.accepted_quantity,
            "rejected_quantity": line.rejected_quantity,
            "rejection_reason": line.rejection_reason,
        }
        line.requested_quantity = requested
        line.accepted_quantity = Decimal(accepted)
        line.rejected_quantity = Decimal(rejected)
        line.rejection_reason = combined_reason
        line.save(update_fields=[
            "requested_quantity", "accepted_quantity", "rejected_quantity", "rejection_reason",
        ])
        financial_changes[line_id] = {
            "accepted_quantity": str(accepted), "rejected_quantity": str(rejected),
            "original_unit_price": str(operation["original_unit_price"]),
            "rejection_reason": combined_reason or "",
        }

    result = correct_posted_return(
        return_id=return_id, changes=financial_changes, reason=reason,
        actor_id=actor_id, request_key=request_key, force_line_ids=set(line_ids),
        previous_line_values=previous_line_values,
    )
    AuditLog.objects.create(
        entity_type="return", entity_id=return_id, action="piece_set_corrected",
        details={"request_key": request_key, "payload_hash": payload_hash,
                 "actor_id": actor_id, "reason": reason.strip(), "pieces": piece_snapshots},
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('aht_rms.correction_key', %s, true)", [previous_key])
    return result


def corrected_stock_delta(*, return_type, old_quantity, new_quantity, current_stock):
    """Signed inventory adjustment and resulting balance for one locked stock key."""
    if return_type not in ("sales", "purchase"):
        raise ValidationError("نوع المرتجع غير صالح.")
    direction = 1 if return_type == "sales" else -1
    delta = (new_quantity - old_quantity) * direction
    balance = current_stock + delta
    if balance < 0:
        raise ValidationError("تصحيح الكمية يؤدي إلى رصيد مخزون سالب.")
    if balance >= Decimal("100000000000"):
        raise ValidationError("رصيد المخزون بعد التصحيح يتجاوز الحد المسموح.")
    return delta, balance


def order_stock_corrections(snapshots, return_type):
    """Order compensating stock entries so receipts precede issues."""
    if return_type not in ("sales", "purchase"):
        raise ValidationError("نوع المرتجع غير صالح.")
    direction = 1 if return_type == "sales" else -1
    return sorted(snapshots, key=lambda snapshot: (
        -(Decimal(snapshot["new_quantity"]) - Decimal(snapshot["old_quantity"])) * direction,
        snapshot["line_id"],
    ))
