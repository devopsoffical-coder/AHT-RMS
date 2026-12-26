"""Validation primitives for atomic posted-return corrections.

No database writes occur here; the caller must hold the return lock.
"""
from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError

QTY = Decimal("0.001")
PRICE = Decimal("0.01")


def validate_correction(lines, changes):
    """Validate a complete set of edits before any ledger or inventory write.

    lines maps integer IDs to (requested, accepted, rejected, unit_price).
    changes maps integer IDs to dictionaries containing accepted_quantity,
    rejected_quantity and original_unit_price.
    """
    if not changes:
        raise ValidationError("يجب تحديد صنف واحد على الأقل للتصحيح.")
    result = {}
    for line_id, change in changes.items():
        if line_id not in lines:
            raise ValidationError("صنف التصحيح لا يتبع المرتجع.")
        if not isinstance(change, dict) or not change or set(change) - {
            "accepted_quantity", "rejected_quantity", "original_unit_price"
        }:
            raise ValidationError("حقول التصحيح غير صالحة.")
        requested, old_accepted, old_rejected, old_price = lines[line_id]
        def parse(field, old, quantum):
            try:
                value = Decimal(str(change.get(field, old)))
                if not value.is_finite() or value < 0 or value != value.quantize(quantum):
                    raise ValueError()
                return value.quantize(quantum)
            except (InvalidOperation, ValueError, TypeError):
                raise ValidationError("القيمة يجب أن تكون غير سالبة وبدقة صالحة.")
        accepted = parse("accepted_quantity", old_accepted, QTY)
        rejected = parse("rejected_quantity", old_rejected, QTY)
        price = parse("original_unit_price", old_price, PRICE)
        if accepted + rejected != requested:
            raise ValidationError("يجب أن يساوي مجموع المقبول والمرفوض الكمية المطلوبة.")
        result[line_id] = {
            "accepted_quantity": accepted, "rejected_quantity": rejected,
            "original_unit_price": price,
        }
    return result
