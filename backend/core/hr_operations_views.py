"""HR operations APIs for leave, advances, penalties and payroll."""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from .hr_views import _hr_access, _hr_error
from .models import (
    HRAdvance, HRAuditEvent, HREmployee, HRLeaveRequest, HRPayrollEntry,
    HRPayrollPeriod, HRPenalty,
)


def _date(value):
    return date.fromisoformat(str(value))


def _money(value, *, allow_zero=True):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < (0 if allow_zero else Decimal("0.01")):
        raise ValueError
    return amount.quantize(Decimal("0.01"))


def _audit(request, entity, action, before=None, after=None, reason=""):
    HRAuditEvent.objects.create(
        actor_user_id=request.user.pk, entity_type=entity.__class__.__name__,
        entity_id=entity.pk, action=action, before_data=before,
        after_data=after, reason=reason or None,
    )


class HRAdvancesAPIView(APIView):
    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        rows = HRAdvance.objects.select_related("employee")
        status = request.query_params.get("status")
        employee_id = request.query_params.get("employee_id")
        if status:
            rows = rows.filter(status=status)
        if employee_id:
            rows = rows.filter(employee_id=employee_id)
        return Response([{
            "id": x.id, "employee_id": x.employee_id, "employee_no": x.employee.employee_no,
            "employee_name": x.employee.full_name, "request_date": x.request_date.isoformat(),
            "amount": str(x.amount), "reason": x.reason, "installments": x.installments,
            "status": x.status, "repaid_amount": str(x.repaid_amount), "notes": x.notes or "",
        } for x in rows[:1000]])

    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        try:
            employee = HREmployee.objects.get(pk=int(data.get("employee_id")), employment_status="active")
            amount = _money(data.get("amount"), allow_zero=False)
            installments = int(data.get("installments", 1))
            if not 1 <= installments <= 36:
                raise ValueError
            reason = str(data.get("reason", "")).strip()
            if not reason:
                raise ValueError
            row = HRAdvance.objects.create(
                employee=employee, request_date=_date(data.get("request_date")),
                amount=amount, reason=reason, installments=installments,
                notes=str(data.get("notes", "")).strip() or None,
            )
            _audit(request, row, "requested", after={"amount": str(amount), "installments": installments}, reason=reason)
            return Response({"id": row.pk, "status": row.status}, status=201)
        except HREmployee.DoesNotExist:
            return _hr_error("الموظف غير موجود أو غير نشط.", 404)
        except (TypeError, ValueError, InvalidOperation):
            return _hr_error("تحقق من الموظف والتاريخ والمبلغ وعدد الأقساط وسبب السلفة.")


class HRAdvanceActionAPIView(APIView):
    @transaction.atomic
    def post(self, request, advance_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            row = HRAdvance.objects.select_for_update().get(pk=advance_id)
        except HRAdvance.DoesNotExist:
            return _hr_error("السلفة غير موجودة.", 404)
        action = request.data.get("action")
        before = {"status": row.status, "repaid_amount": str(row.repaid_amount)}
        if action == "approve" and row.status == "requested":
            row.status = "approved"
            row.approved_by_id = request.user.pk
            row.approved_at = timezone.now()
        elif action == "reject" and row.status == "requested":
            row.status = "rejected"
        elif action == "pay" and row.status == "approved":
            row.status = "paid"
            row.paid_by_id = request.user.pk
            row.paid_at = timezone.now()
        elif action == "repay" and row.status in {"paid", "closed"}:
            try:
                row.repaid_amount = _money(row.repaid_amount + _money(request.data.get("amount"), allow_zero=False))
            except (ValueError, InvalidOperation):
                return _hr_error("قيمة السداد غير صحيحة.")
            if row.repaid_amount > row.amount:
                return _hr_error("إجمالي السداد لا يمكن أن يتجاوز قيمة السلفة.")
            if row.repaid_amount == row.amount:
                row.status = "closed"
        else:
            return _hr_error("الإجراء غير متاح في الحالة الحالية.", 409)
        row.save()
        _audit(request, row, action, before=before, after={"status": row.status, "repaid_amount": str(row.repaid_amount)})
        return Response({"id": row.pk, "status": row.status, "repaid_amount": str(row.repaid_amount)})


class HRPenaltiesAPIView(APIView):
    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        rows = HRPenalty.objects.select_related("employee", "applied_period")
        if request.query_params.get("status"):
            rows = rows.filter(status=request.query_params["status"])
        return Response([{
            "id": x.id, "employee_id": x.employee_id, "employee_no": x.employee.employee_no,
            "employee_name": x.employee.full_name, "penalty_date": x.penalty_date.isoformat(),
            "penalty_type": x.penalty_type, "reason": x.reason, "amount": str(x.amount),
            "status": x.status, "applied_period_id": x.applied_period_id,
        } for x in rows[:1000]])

    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        try:
            employee = HREmployee.objects.get(pk=int(data.get("employee_id")))
            kind = str(data.get("penalty_type", ""))
            if kind not in {"warning", "deduction", "suspension", "other"}:
                raise ValueError
            reason = str(data.get("reason", "")).strip()
            if not reason:
                raise ValueError
            amount = _money(data.get("amount", 0))
            if kind != "deduction" and amount:
                raise ValueError
            row = HRPenalty.objects.create(employee=employee, penalty_date=_date(data.get("penalty_date")),
                penalty_type=kind, reason=reason, amount=amount, notes=str(data.get("notes", "")).strip() or None)
            _audit(request, row, "created", after={"type": kind, "amount": str(amount)}, reason=reason)
            return Response({"id": row.pk, "status": row.status}, status=201)
        except HREmployee.DoesNotExist:
            return _hr_error("الموظف غير موجود.", 404)
        except (TypeError, ValueError, InvalidOperation):
            return _hr_error("تحقق من بيانات الجزاء ونوعه وقيمته وسببه.")


class HRPenaltyActionAPIView(APIView):
    @transaction.atomic
    def post(self, request, penalty_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            row = HRPenalty.objects.select_for_update().get(pk=penalty_id)
        except HRPenalty.DoesNotExist:
            return _hr_error("الجزاء غير موجود.", 404)
        action = request.data.get("action")
        before = {"status": row.status, "applied_period_id": row.applied_period_id}
        if action == "approve" and row.status == "pending":
            row.status = "approved"
            row.approved_by_id = request.user.pk
            row.approved_at = timezone.now()
        elif action == "reject" and row.status == "pending":
            row.status = "rejected"
        elif action == "apply" and row.status == "approved":
            if row.penalty_type != "deduction" or row.amount <= 0:
                return _hr_error("لا يمكن ترحيل هذا الجزاء إلى المرتبات لأنه ليس خصمًا ماليًا بقيمة صحيحة.", 409)
            try:
                period_id = int(request.data.get("period_id"))
                period = HRPayrollPeriod.objects.select_for_update().get(pk=period_id)
            except (TypeError, ValueError):
                return _hr_error("اختر فترة مرتبات صحيحة.")
            except HRPayrollPeriod.DoesNotExist:
                return _hr_error("فترة المرتبات غير موجودة.", 404)
            if period.status != "draft":
                return _hr_error("يجب أن تكون فترة المرتبات مسودة قبل إضافة الخصم.", 409)
            try:
                entry = HRPayrollEntry.objects.select_for_update().get(
                    period=period, employee_id=row.employee_id
                )
            except HRPayrollEntry.DoesNotExist:
                return _hr_error("لا يوجد بند مرتب لهذا الموظف في الفترة المحددة.", 404)
            before_entry = {
                "penalty_deduction": str(entry.penalty_deduction),
                "net_salary": str(entry.net_salary),
            }
            entry.penalty_deduction = (entry.penalty_deduction + row.amount).quantize(Decimal("0.01"))
            total = entry.base_salary + entry.allowances + entry.bonuses
            deductions = entry.attendance_deduction + entry.advance_deduction + entry.penalty_deduction + entry.other_deductions
            entry.net_salary = (total - deductions).quantize(Decimal("0.01"))
            if entry.net_salary < 0:
                return _hr_error("قيمة الجزاء تجعل صافي المرتب سالبًا؛ راجع بند المرتب أولًا.")
            entry.save(update_fields=["penalty_deduction", "net_salary", "updated_at"])
            row.status = "applied"
            row.applied_period = period
            row.save(update_fields=["status", "applied_period", "updated_at"])
            _audit(request, entry, "penalty_applied", before=before_entry, after={
                "penalty_deduction": str(entry.penalty_deduction),
                "net_salary": str(entry.net_salary), "penalty_id": row.pk,
            }, reason=row.reason)
        else:
            return _hr_error("الإجراء غير متاح في الحالة الحالية.", 409)
        row.save()
        _audit(request, row, action, before=before, after={"status": row.status, "applied_period_id": row.applied_period_id})
        return Response({"id": row.pk, "status": row.status, "applied_period_id": row.applied_period_id})


class HRLeavesAPIView(APIView):
    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        rows = HRLeaveRequest.objects.select_related("employee")
        if request.query_params.get("status"):
            rows = rows.filter(status=request.query_params["status"])
        if request.query_params.get("employee_id"):
            rows = rows.filter(employee_id=request.query_params["employee_id"])
        return Response([{
            "id": x.id, "employee_id": x.employee_id, "employee_no": x.employee.employee_no,
            "employee_name": x.employee.full_name, "leave_type": x.leave_type,
            "start_date": x.start_date.isoformat(), "end_date": x.end_date.isoformat(),
            "paid": x.paid, "reason": x.reason or "", "status": x.status,
        } for x in rows[:1000]])

    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        try:
            employee = HREmployee.objects.get(pk=int(data.get("employee_id")))
            kind = str(data.get("leave_type", ""))
            if kind not in {"annual", "sick", "unpaid", "emergency", "other"}:
                raise ValueError
            start, end = _date(data.get("start_date")), _date(data.get("end_date"))
            if end < start:
                raise ValueError
            paid = data.get("paid", True)
            if not isinstance(paid, bool) or (kind == "unpaid" and paid):
                raise ValueError
            row = HRLeaveRequest.objects.create(employee=employee, leave_type=kind, start_date=start,
                end_date=end, paid=paid, reason=str(data.get("reason", "")).strip() or None,
                notes=str(data.get("notes", "")).strip() or None)
            _audit(request, row, "requested", after={"leave_type": kind, "start_date": start.isoformat(), "end_date": end.isoformat()})
            return Response({"id": row.pk, "status": row.status}, status=201)
        except HREmployee.DoesNotExist:
            return _hr_error("الموظف غير موجود.", 404)
        except (TypeError, ValueError):
            return _hr_error("تحقق من الموظف ونوع الإجازة والفترة.")


class HRLeaveActionAPIView(APIView):
    @transaction.atomic
    def post(self, request, leave_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            row = HRLeaveRequest.objects.select_for_update().get(pk=leave_id)
        except HRLeaveRequest.DoesNotExist:
            return _hr_error("طلب الإجازة غير موجود.", 404)
        action = request.data.get("action")
        before = {
            "status": row.status,
            "start_date": row.start_date.isoformat(),
            "end_date": row.end_date.isoformat(),
            "paid": row.paid,
        }
        if action == "approve" and row.status == "requested":
            # Serialize approvals per employee to prevent concurrent overlapping approvals.
            HREmployee.objects.select_for_update().get(pk=row.employee_id)
            overlapping = HRLeaveRequest.objects.filter(employee_id=row.employee_id, status="approved",
                start_date__lte=row.end_date, end_date__gte=row.start_date).exclude(pk=row.pk).exists()
            if overlapping:
                return _hr_error("توجد إجازة معتمدة متداخلة للموظف.", 409)
            row.status = "approved"
            row.approved_by_id = request.user.pk
            row.approved_at = timezone.now()
        elif action == "reject" and row.status == "requested":
            row.status = "rejected"
        elif action == "cancel" and row.status in {"requested", "approved"}:
            row.status = "cancelled"
        else:
            return _hr_error("الإجراء غير متاح في الحالة الحالية.", 409)
        row.save()
        _audit(request, row, action, before=before, after={
            "status": row.status,
            "start_date": row.start_date.isoformat(),
            "end_date": row.end_date.isoformat(),
            "paid": row.paid,
        })
        return Response({"id": row.pk, "status": row.status})


class HRPayrollPeriodsAPIView(APIView):
    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        return Response([{
            "id": x.id, "period_code": x.period_code, "period_start": x.period_start.isoformat(),
            "period_end": x.period_end.isoformat(), "status": x.status,
            "employee_count": x.entries.count(),
            "total_net": str(sum((e.net_salary for e in x.entries.all()), Decimal("0"))),
        } for x in HRPayrollPeriod.objects.all()[:500]])

    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        try:
            code = str(data.get("period_code", "")).strip()
            start, end = _date(data.get("period_start")), _date(data.get("period_end"))
            if not code or end < start:
                raise ValueError
            with transaction.atomic():
                # Serialize period creation even when the table is empty, then reject
                # overlapping non-cancelled payroll windows.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(6812345101)")
                overlap = HRPayrollPeriod.objects.filter(
                    period_start__lte=end, period_end__gte=start
                ).exclude(status="cancelled").exists()
                if overlap:
                    return _hr_error("توجد فترة مرتبات أخرى تتداخل مع التواريخ المحددة.", 409)
                period = HRPayrollPeriod.objects.create(period_code=code, period_start=start,
                    period_end=end, created_by_id=request.user.pk, notes=str(data.get("notes", "")).strip() or None)
                employees = HREmployee.objects.filter(employment_status="active").order_by("id")
                for employee in employees:
                    base = _money(employee.basic_salary)
                    HRPayrollEntry.objects.create(period=period, employee=employee, base_salary=base, net_salary=base)
                _audit(request, period, "created", after={"period_code": code, "employee_count": employees.count()})
            return Response({"id": period.pk, "period_code": code, "employee_count": period.entries.count()}, status=201)
        except IntegrityError:
            return _hr_error("كود فترة المرتبات مستخدم بالفعل.", 409)
        except (TypeError, ValueError):
            return _hr_error("تحقق من كود الفترة وتاريخي البداية والنهاية.")


class HRPayrollPeriodActionAPIView(APIView):
    def get(self, request, period_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            period = HRPayrollPeriod.objects.get(pk=period_id)
        except HRPayrollPeriod.DoesNotExist:
            return _hr_error("فترة المرتبات غير موجودة.", 404)
        entries = period.entries.select_related("employee").order_by("employee__employee_no")
        return Response({"id": period.pk, "period_code": period.period_code, "period_start": period.period_start.isoformat(),
            "period_end": period.period_end.isoformat(), "status": period.status, "entries": [{
                "id": e.pk, "employee_id": e.employee_id, "employee_no": e.employee.employee_no,
                "employee_name": e.employee.full_name, "base_salary": str(e.base_salary),
                "allowances": str(e.allowances), "bonuses": str(e.bonuses),
                "attendance_deduction": str(e.attendance_deduction), "advance_deduction": str(e.advance_deduction),
                "penalty_deduction": str(e.penalty_deduction), "other_deductions": str(e.other_deductions),
                "net_salary": str(e.net_salary), "payment_status": e.payment_status, "paid_amount": str(e.paid_amount),
            } for e in entries]})

    @transaction.atomic
    def post(self, request, period_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            period = HRPayrollPeriod.objects.select_for_update().get(pk=period_id)
        except HRPayrollPeriod.DoesNotExist:
            return _hr_error("فترة المرتبات غير موجودة.", 404)
        action = request.data.get("action")
        if action == "approve" and period.status == "draft":
            period.status = "approved"
            period.approved_by_id = request.user.pk
            period.approved_at = timezone.now()
        elif action == "post" and period.status == "approved":
            period.status = "posted"
            period.posted_by_id = request.user.pk
            period.posted_at = timezone.now()
        elif action == "cancel" and period.status == "draft":
            period.status = "cancelled"
        else:
            return _hr_error("الإجراء غير متاح في الحالة الحالية.", 409)
        period.save()
        _audit(request, period, action, after={"status": period.status})
        return Response({"id": period.pk, "status": period.status})
