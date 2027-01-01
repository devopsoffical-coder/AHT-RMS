from decimal import Decimal, InvalidOperation

from django.db import transaction

from rest_framework.response import Response
from rest_framework.views import APIView

from .hr_operations_views import _audit, _money
from .hr_views import _hr_access, _hr_error
from .models import HRPayrollEntry


class HRPayrollEntryAPIView(APIView):
    @transaction.atomic
    def patch(self, request, entry_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            entry = HRPayrollEntry.objects.select_for_update().select_related("period").get(pk=entry_id)
        except HRPayrollEntry.DoesNotExist:
            return _hr_error("بند المرتب غير موجود.", 404)
        data = request.data
        before = {"net_salary": str(entry.net_salary), "paid_amount": str(entry.paid_amount), "payment_status": entry.payment_status}
        money_fields = ("allowances", "bonuses", "attendance_deduction", "advance_deduction", "penalty_deduction", "other_deductions")
        try:
            parsed_money = {field: _money(data[field]) for field in money_fields if field in data}
            changed_money = any(getattr(entry, field) != value for field, value in parsed_money.items())
            if changed_money and entry.period.status != "draft":
                return _hr_error("لا يمكن تعديل مكونات المرتب بعد اعتماد الفترة.", 409)
            for field, value in parsed_money.items():
                setattr(entry, field, value)
            total = entry.base_salary + entry.allowances + entry.bonuses
            deductions = entry.attendance_deduction + entry.advance_deduction + entry.penalty_deduction + entry.other_deductions
            entry.net_salary = (total - deductions).quantize(Decimal("0.01"))
            if entry.net_salary < 0:
                return _hr_error("إجمالي الخصومات أكبر من المستحقات.")
            if "paid_amount" in data:
                requested_paid = _money(data["paid_amount"])
                if requested_paid != entry.paid_amount and entry.period.status != "posted":
                    return _hr_error("لا يمكن تسجيل الدفع قبل ترحيل فترة المرتبات.", 409)
                if requested_paid > entry.net_salary:
                    return _hr_error("المبلغ المدفوع لا يمكن أن يتجاوز صافي المرتب.")
                entry.paid_amount = requested_paid
                entry.payment_status = "paid" if entry.paid_amount == entry.net_salary else ("partially_paid" if entry.paid_amount > 0 else "unpaid")
            entry.notes = str(data.get("notes", entry.notes or "")).strip() or None
            entry.save()
            _audit(request, entry, "updated", before=before, after={"net_salary": str(entry.net_salary), "paid_amount": str(entry.paid_amount), "payment_status": entry.payment_status})
            return Response({"id": entry.pk, "net_salary": str(entry.net_salary), "paid_amount": str(entry.paid_amount), "payment_status": entry.payment_status})
        except (ValueError, InvalidOperation, TypeError):
            return _hr_error("توجد قيمة مالية غير صحيحة.")
