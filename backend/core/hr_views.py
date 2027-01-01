"""Human resources foundation API: employee registry and shift definitions."""
from datetime import date, datetime, timedelta
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import HRAttendanceRecord, HRAuditEvent, HRDepartment, HREmployee, HRJobTitle, HRWorkShift


def _hr_error(message, status=400):
    return Response({"error": message}, status=status)


def _hr_audit(request, entity_type, entity_id, action, before=None, after=None, reason=None):
    HRAuditEvent.objects.create(actor_user_id=request.user.pk, entity_type=entity_type, entity_id=entity_id,
        action=action, before_data=before, after_data=after, reason=reason or None)


def _hr_access(request):
    """Use Django model permissions for each HR area and operation."""
    user = request.user
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True

    path = request.path_info.rstrip("/") or "/"
    method = request.method.upper()
    model = ""
    action = "view" if method == "GET" else "change"

    if path == "/api/hr/employees":
        model = "hremployee"
        action = {"GET": "view", "POST": "add"}.get(method, "change")
    elif path.startswith("/api/hr/employees/"):
        model = "hremployee"
    elif path.startswith("/api/hr/lookups/"):
        kind = path.split("/")[4] if len(path.split("/")) > 4 else ""
        model = {"departments": "hrdepartment", "job-titles": "hrjobtitle", "shifts": "hrworkshift"}.get(kind, "")
        if method == "POST":
            action = "add"
    elif path == "/api/hr/attendance":
        model = "hrattendancerecord"
        if method == "POST":
            action = "add" if request.data.get("action") == "check_in" else "change"
    elif path == "/api/hr/advances":
        model = "hradvance"
        if method == "POST":
            action = "add"
    elif path.startswith("/api/hr/advances/"):
        model = "hradvance"
    elif path == "/api/hr/penalties":
        model = "hrpenalty"
        if method == "POST":
            action = "add"
    elif path.startswith("/api/hr/penalties/"):
        model = "hrpenalty"
    elif path == "/api/hr/leaves":
        model = "hrleaverequest"
        if method == "POST":
            action = "add"
    elif path.startswith("/api/hr/leaves/"):
        model = "hrleaverequest"
    elif path == "/api/hr/payroll/periods":
        model = "hrpayrollperiod"
        if method == "POST":
            action = "add"
    elif path.startswith("/api/hr/payroll/periods/"):
        model = "hrpayrollperiod"
    elif path.startswith("/api/hr/payroll/entries/"):
        model = "hrpayrollentry"

    return bool(model and user.has_perm(f"core.{action}_{model}"))


def _employee_payload(employee):
    return {
        "id": employee.id, "employee_no": employee.employee_no,
        "full_name": employee.full_name, "national_id": employee.national_id or "",
        "phone": employee.phone or "", "email": employee.email or "",
        "address": employee.address or "", "hire_date": employee.hire_date.isoformat(),
        "employment_status": employee.employment_status,
        "department_id": employee.department_id, "department_name": employee.department.name if employee.department_id else "",
        "job_title_id": employee.job_title_id, "job_title_name": employee.job_title.name if employee.job_title_id else "",
        "branch_id": employee.branch_id, "manager_id": employee.manager_id,
        "contract_type": employee.contract_type,
        "contract_start": employee.contract_start.isoformat() if employee.contract_start else "",
        "contract_end": employee.contract_end.isoformat() if employee.contract_end else "",
        "basic_salary": str(employee.basic_salary), "notes": employee.notes or "",
        "created_at": employee.created_at.isoformat(), "updated_at": employee.updated_at.isoformat(),
    }


class HREmployeesAPIView(APIView):
    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        rows = HREmployee.objects.select_related("department", "job_title").all()
        status = request.query_params.get("status")
        if status:
            rows = rows.filter(employment_status=status)
        query = request.query_params.get("q", "").strip()
        if query:
            rows = rows.filter(Q(employee_no__icontains=query) | Q(full_name__icontains=query) | Q(phone__icontains=query))
        return Response([_employee_payload(row) for row in rows[:1000]])

    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        name = str(data.get("full_name", "")).strip()
        if not name:
            return _hr_error("اسم الموظف مطلوب.")
        try:
            hire_date = date.fromisoformat(str(data.get("hire_date", "")))
            contract_start = date.fromisoformat(str(data["contract_start"])) if data.get("contract_start") else None
            contract_end = date.fromisoformat(str(data["contract_end"])) if data.get("contract_end") else None
            if contract_start and contract_end and contract_end < contract_start:
                return _hr_error("تاريخ نهاية العقد لا يمكن أن يسبق تاريخ بدايته.")
            salary = Decimal(str(data.get("basic_salary", "0")))
            if not salary.is_finite() or salary < 0:
                raise ValueError
            with transaction.atomic():
                employee = HREmployee.objects.create(
                    employee_no=f"TMP-{uuid4().hex[:25]}", full_name=name,
                    national_id=(str(data.get("national_id", "")).strip() or None),
                    phone=(str(data.get("phone", "")).strip() or None),
                    email=(str(data.get("email", "")).strip() or None),
                    address=str(data.get("address", "")).strip(),
                    hire_date=hire_date,
                    employment_status=data.get("employment_status", "active"),
                    department_id=data.get("department_id") or None,
                    job_title_id=data.get("job_title_id") or None,
                    branch_id=data.get("branch_id") or None,
                    manager_id=data.get("manager_id") or None,
                    contract_type=data.get("contract_type", "permanent"),
                    contract_start=contract_start,
                    contract_end=contract_end,
                    basic_salary=salary, notes=str(data.get("notes", "")).strip(),
                )
                employee.employee_no = f"EMP-{employee.pk:06d}"
                employee.save(update_fields=["employee_no"])
            _hr_audit(request, "employee", employee.pk, "created", after={"employee_no": employee.employee_no, "full_name": employee.full_name, "basic_salary": str(employee.basic_salary)})
            return Response(_employee_payload(employee), status=201)
        except (ValueError, InvalidOperation, TypeError):
            return _hr_error("تحقق من تاريخ التعيين والمرتب والبيانات المدخلة.")
        except IntegrityError:
            return _hr_error("الرقم القومي مكرر أو توجد بيانات مرتبطة غير صحيحة.")


class HREmployeeDetailAPIView(APIView):
    def patch(self, request, employee_id):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        try:
            employee = HREmployee.objects.get(pk=employee_id)
        except HREmployee.DoesNotExist:
            return _hr_error("الموظف غير موجود.", 404)
        before = {"full_name": employee.full_name, "employment_status": employee.employment_status, "basic_salary": str(employee.basic_salary), "department_id": employee.department_id, "job_title_id": employee.job_title_id}
        data = request.data
        allowed = {
            "full_name": str, "national_id": str, "phone": str, "email": str,
            "address": str, "employment_status": str, "contract_type": str, "notes": str,
        }
        for field, converter in allowed.items():
            if field in data:
                value = converter(data[field]).strip()
                setattr(employee, field, value or None if field in {"national_id", "phone", "email"} else value)
        for field in ("department_id", "job_title_id", "branch_id", "manager_id"):
            if field in data:
                setattr(employee, field.replace("_id", "_id"), data[field] or None)
        for field in ("hire_date", "contract_start", "contract_end"):
            if field in data:
                try:
                    setattr(employee, field, date.fromisoformat(data[field]) if data[field] else None)
                except (TypeError, ValueError):
                    return _hr_error(f"قيمة {field} غير صحيحة.")
        if "basic_salary" in data:
            try:
                salary = Decimal(str(data["basic_salary"]))
                if not salary.is_finite() or salary < 0:
                    raise ValueError
                employee.basic_salary = salary
            except (ValueError, InvalidOperation):
                return _hr_error("المرتب الأساسي يجب أن يكون رقمًا موجبًا أو صفرًا.")
        if not employee.full_name or (employee.contract_start and employee.contract_end and employee.contract_end < employee.contract_start):
            return _hr_error("تحقق من اسم الموظف وتواريخ العقد.")
        try:
            employee.save()
        except IntegrityError:
            return _hr_error("الرقم القومي مكرر أو توجد بيانات مرتبطة غير صحيحة.")
        _hr_audit(request, "employee", employee.pk, "updated", before=before, after={"full_name": employee.full_name, "employment_status": employee.employment_status, "basic_salary": str(employee.basic_salary), "department_id": employee.department_id, "job_title_id": employee.job_title_id})
        return Response(_employee_payload(employee))



class HRAttendanceAPIView(APIView):
    """Manual attendance actions; work_date always means the shift start date."""

    def get(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        rows = HRAttendanceRecord.objects.select_related("employee", "shift").order_by("-work_date", "employee__full_name")
        work_date = request.query_params.get("work_date")
        if work_date:
            try:
                rows = rows.filter(work_date=date.fromisoformat(work_date))
            except ValueError:
                return _hr_error("تاريخ العمل غير صحيح.")
        employee_id = request.query_params.get("employee_id")
        if employee_id:
            rows = rows.filter(employee_id=employee_id)
        return Response([{
            "id": row.id, "employee_id": row.employee_id,
            "employee_no": row.employee.employee_no, "employee_name": row.employee.full_name,
            "shift_id": row.shift_id, "shift_name": row.shift.name,
            "work_date": row.work_date.isoformat(),
            "check_in_at": row.check_in_at.isoformat() if row.check_in_at else None,
            "check_out_at": row.check_out_at.isoformat() if row.check_out_at else None,
            "attendance_status": row.attendance_status, "source": row.source,
            "notes": row.notes or "",
        } for row in rows[:1000]])

    @transaction.atomic
    def post(self, request):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        action = data.get("action")
        if action == "correct":
            attendance_id = data.get("attendance_id")
            reason = str(data.get("reason", "")).strip()
            if not reason:
                return _hr_error("سبب تصحيح الحضور أو الانصراف مطلوب.")
            if "check_in_at" not in data and "check_out_at" not in data:
                return _hr_error("أدخل وقت الحضور أو الانصراف المطلوب تصحيحه.")
            try:
                with transaction.atomic():
                    record = HRAttendanceRecord.objects.select_for_update().get(pk=int(attendance_id))
                    before = {
                        "check_in_at": record.check_in_at.isoformat() if record.check_in_at else None,
                        "check_out_at": record.check_out_at.isoformat() if record.check_out_at else None,
                    }
                    for field in ("check_in_at", "check_out_at"):
                        if field in data:
                            raw = data[field]
                            if raw in (None, ""):
                                setattr(record, field, None)
                            else:
                                parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                                if timezone.is_naive(parsed):
                                    parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
                                setattr(record, field, parsed)
                    if record.check_in_at and record.check_out_at and record.check_out_at <= record.check_in_at:
                        return _hr_error("وقت الانصراف يجب أن يكون بعد وقت الحضور.")
                    if record.check_in_at is None and record.check_out_at is not None:
                        return _hr_error("لا يمكن تسجيل انصراف دون وقت حضور.")
                    record.attendance_status = "present" if record.check_in_at or record.check_out_at else "incomplete"
                    record.reviewed_by_id = request.user.pk
                    record.reviewed_at = timezone.now()
                    record.save(update_fields=["check_in_at", "check_out_at", "attendance_status", "reviewed_by_id", "reviewed_at", "updated_at"])
                    after = {
                        "check_in_at": record.check_in_at.isoformat() if record.check_in_at else None,
                        "check_out_at": record.check_out_at.isoformat() if record.check_out_at else None,
                    }
                    _hr_audit(request, "attendance", record.pk, "corrected", before=before, after=after, reason=reason)
                return Response({"id": record.pk, **after, "attendance_status": record.attendance_status})
            except (TypeError, ValueError):
                return _hr_error("معرّف السجل أو صيغة التاريخ والوقت غير صحيحة.")
            except HRAttendanceRecord.DoesNotExist:
                return _hr_error("سجل الحضور غير موجود.", 404)

        if action not in {"check_in", "check_out", "mark_absent"}:
            return _hr_error("نوع حركة الحضور غير صحيح.")
        try:
            employee_id = int(data.get("employee_id"))
            shift_id = int(data.get("shift_id"))
            work_date = date.fromisoformat(str(data.get("work_date", "")))
            employee = HREmployee.objects.get(pk=employee_id, employment_status="active")
            shift = HRWorkShift.objects.get(pk=shift_id, is_active=True)
        except (TypeError, ValueError):
            return _hr_error("اختر موظفًا ووردية وأدخل تاريخ العمل بصورة صحيحة.")
        except (HREmployee.DoesNotExist, HRWorkShift.DoesNotExist):
            return _hr_error("الموظف أو الوردية غير موجودة أو غير نشطة.", 404)

        now = timezone.now()
        created = False
        try:
            if action == "mark_absent":
                reason = str(data.get("reason", "")).strip()
                if not reason:
                    return _hr_error("سبب تسجيل الغياب مطلوب.")
                record, created = HRAttendanceRecord.objects.get_or_create(
                    employee=employee, shift=shift, work_date=work_date,
                    defaults={"attendance_status": "absent", "source": "manual", "notes": reason},
                )
                if not created:
                    if record.check_in_at or record.check_out_at or record.attendance_status in {"absent", "leave", "holiday"}:
                        return _hr_error("يوجد سجل حضور أو غياب أو إجازة أو عطلة مسجل بالفعل لهذه الوردية.", 409)
                    record.attendance_status = "absent"
                    record.notes = reason
                    record.save(update_fields=["attendance_status", "notes", "updated_at"])
            elif action == "check_in":
                record, created = HRAttendanceRecord.objects.get_or_create(
                    employee=employee, shift=shift, work_date=work_date,
                    defaults={"check_in_at": now, "attendance_status": "present", "source": "manual"},
                )
                if not created:
                    if record.attendance_status in {"absent", "leave", "holiday"}:
                        return _hr_error("لا يمكن تسجيل الحضور فوق سجل غياب أو إجازة أو عطلة؛ استخدم تصحيح الحضور بسبب موثق.", 409)
                    if record.check_in_at:
                        return _hr_error("تم تسجيل حضور الموظف لهذه الوردية بالفعل.", 409)
                    record.check_in_at = now
                    record.attendance_status = "present"
                    record.save(update_fields=["check_in_at", "attendance_status", "updated_at"])
            else:
                record = HRAttendanceRecord.objects.select_for_update().filter(
                    employee=employee, shift=shift, work_date=work_date
                ).first()
                # If the operator opens today's screen after midnight, an overnight
                # shift may still belong to yesterday's work_date.
                local_now = timezone.localtime(now)
                if (
                    not record and shift.ends_next_day
                    and local_now.date() == work_date
                    and local_now.time() <= shift.end_time
                ):
                    previous_work_date = work_date - timedelta(days=1)
                    record = HRAttendanceRecord.objects.select_for_update().filter(
                        employee=employee, shift=shift, work_date=previous_work_date
                    ).first()
                if not record or not record.check_in_at:
                    return _hr_error("لا يمكن تسجيل الانصراف قبل تسجيل الحضور.", 409)
                if record.check_out_at:
                    return _hr_error("تم تسجيل الانصراف لهذه الوردية بالفعل.", 409)
                record.check_out_at = now
                record.save(update_fields=["check_out_at", "updated_at"])
        except IntegrityError:
            return _hr_error("توجد حركة حضور مسجلة بالفعل لهذا الموظف والوردية والتاريخ.", 409)

        _hr_audit(request, "attendance", record.pk, action, after={"employee_id": record.employee_id, "shift_id": record.shift_id, "work_date": record.work_date.isoformat(), "check_in_at": record.check_in_at.isoformat() if record.check_in_at else None, "check_out_at": record.check_out_at.isoformat() if record.check_out_at else None, "attendance_status": record.attendance_status}, reason=str(data.get("reason", "")).strip() or None)
        return Response({
            "id": record.id, "employee_id": record.employee_id, "shift_id": record.shift_id,
            "work_date": record.work_date.isoformat(),
            "check_in_at": record.check_in_at.isoformat() if record.check_in_at else None,
            "check_out_at": record.check_out_at.isoformat() if record.check_out_at else None,
            "attendance_status": record.attendance_status,
        }, status=201 if created else 200)


class HRLookupsAPIView(APIView):
    def get(self, request, kind):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        models = {"departments": HRDepartment, "job-titles": HRJobTitle, "shifts": HRWorkShift}
        model = models.get(kind)
        if model is None:
            return _hr_error("نوع البيانات غير صحيح.", 404)
        rows = model.objects.filter(is_active=True)
        if kind == "shifts":
            return Response([{
                "id": row.id, "code": row.code, "name": row.name,
                "start_time": row.start_time.strftime("%H:%M"),
                "end_time": row.end_time.strftime("%H:%M"),
                "ends_next_day": row.ends_next_day,
                "duration_minutes": row.duration_minutes,
                "grace_minutes": row.grace_minutes,
            } for row in rows])
        return Response([{"id": row.id, "code": row.code, "name": row.name} for row in rows])

    @transaction.atomic
    def patch(self, request, kind):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية تعديل بيانات الموارد البشرية.", 403)
        models = {"departments": HRDepartment, "job-titles": HRJobTitle, "shifts": HRWorkShift}
        model = models.get(kind)
        if model is None:
            return _hr_error("نوع البيانات غير صحيح.", 404)
        try:
            row = model.objects.select_for_update().get(pk=int(request.data.get("id")))
        except (TypeError, ValueError):
            return _hr_error("معرّف السجل غير صحيح.")
        except model.DoesNotExist:
            return _hr_error("السجل غير موجود.", 404)

        before = {"code": row.code, "name": row.name, "is_active": row.is_active}
        data = request.data
        code = str(data.get("code", row.code)).strip()
        name = str(data.get("name", row.name)).strip()
        if not code or not name:
            return _hr_error("الكود والاسم مطلوبان.")
        row.code, row.name = code, name
        if "is_active" in data:
            if not isinstance(data["is_active"], bool):
                return _hr_error("حالة التفعيل غير صحيحة.")
            row.is_active = data["is_active"]
        if kind == "shifts":
            from datetime import time
            try:
                row.start_time = time.fromisoformat(str(data.get("start_time", row.start_time.strftime("%H:%M"))))
                row.end_time = time.fromisoformat(str(data.get("end_time", row.end_time.strftime("%H:%M"))))
                overnight = data.get("ends_next_day", row.ends_next_day)
                if not isinstance(overnight, bool):
                    return _hr_error("تحديد امتداد الوردية لليوم التالي غير صحيح.")
                row.ends_next_day = overnight
                row.grace_minutes = int(data.get("grace_minutes", row.grace_minutes))
                if row.grace_minutes < 0 or row.grace_minutes > 360 or (overnight and row.end_time > row.start_time) or (not overnight and row.end_time <= row.start_time):
                    return _hr_error("راجع توقيت بداية ونهاية الوردية وخيار امتدادها لليوم التالي.")
            except (ValueError, TypeError):
                return _hr_error("صيغة الوقت أو فترة السماح غير صحيحة.")
        try:
            row.save()
        except IntegrityError:
            return _hr_error("الكود مستخدم بالفعل.")
        after = {"id": row.pk, "code": row.code, "name": row.name, "is_active": row.is_active}
        if kind == "shifts":
            after.update({"start_time": row.start_time.strftime("%H:%M"), "end_time": row.end_time.strftime("%H:%M"),
                          "ends_next_day": row.ends_next_day, "duration_minutes": row.duration_minutes,
                          "grace_minutes": row.grace_minutes})
        _hr_audit(request, {"departments": "department", "job-titles": "job_title", "shifts": "shift"}[kind],
                  row.pk, "updated" if row.is_active else "deactivated", before=before, after=after,
                  reason=str(data.get("reason", "")).strip() or None)
        return Response(after)

    def post(self, request, kind):
        if not _hr_access(request):
            return _hr_error("ليس لديك صلاحية الوصول إلى شؤون الموظفين.", 403)
        data = request.data
        code, name = str(data.get("code", "")).strip(), str(data.get("name", "")).strip()
        if not code or not name:
            return _hr_error("الكود والاسم مطلوبان.")
        try:
            if kind == "departments":
                row = HRDepartment.objects.create(code=code, name=name)
                result = {"id": row.id, "code": row.code, "name": row.name}
            elif kind == "job-titles":
                row = HRJobTitle.objects.create(code=code, name=name)
                result = {"id": row.id, "code": row.code, "name": row.name}
            elif kind == "shifts":
                from datetime import time
                start = time.fromisoformat(str(data.get("start_time", "")))
                end = time.fromisoformat(str(data.get("end_time", "")))
                overnight = data.get("ends_next_day") is True
                grace = int(data.get("grace_minutes", 0))
                if grace < 0 or grace > 360 or (overnight and end > start) or (not overnight and end <= start):
                    return _hr_error("راجع توقيت بداية ونهاية الوردية وخيار امتدادها لليوم التالي.")
                row = HRWorkShift.objects.create(
                    code=code, name=name, start_time=start, end_time=end,
                    ends_next_day=overnight, grace_minutes=grace,
                )
                result = {"id": row.id, "code": row.code, "name": row.name,
                          "start_time": start.strftime("%H:%M"), "end_time": end.strftime("%H:%M"),
                          "ends_next_day": overnight, "duration_minutes": row.duration_minutes,
                          "grace_minutes": grace}
            else:
                return _hr_error("نوع البيانات غير صحيح.", 404)
            _hr_audit(request, kind.rstrip("s"), row.pk, "created", after=result)
            return Response(result, status=201)
        except (ValueError, TypeError):
            return _hr_error("صيغة الوقت أو فترة السماح غير صحيحة.")
        except IntegrityError:
            return _hr_error("الكود مستخدم بالفعل.")
