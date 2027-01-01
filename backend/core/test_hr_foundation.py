from datetime import date, datetime, timezone as dt_timezone
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.utils import timezone as django_timezone
from rest_framework.test import APITestCase

from .models import HRAttendanceRecord, HRAuditEvent, HRDepartment, HREmployee, HRWorkShift


class HRFoundationApiTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username=f"hr-admin-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
            email="hr-test@example.invalid",
        )
        self.client.force_authenticate(user=self.admin)

    def test_employee_number_is_generated_and_employee_can_be_updated(self):
        response = self.client.post("/api/hr/employees/", {
            "full_name": "موظف اختبار",
            "hire_date": "2026-12-01",
            "basic_salary": "8500.00",
            "phone": "01000000000",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertRegex(response.data["employee_no"], r"^EMP-\d{6}$")
        employee_id = response.data["id"]

        changed = self.client.patch(
            f"/api/hr/employees/{employee_id}/",
            {"employment_status": "on_leave", "basic_salary": "9000"},
            format="json",
        )
        self.assertEqual(changed.status_code, 200, changed.data)
        employee = HREmployee.objects.get(pk=employee_id)
        self.assertEqual(employee.employment_status, "on_leave")
        self.assertEqual(str(employee.basic_salary), "9000.00")

    def test_employee_creation_rejects_reversed_contract_dates(self):
        response = self.client.post("/api/hr/employees/", {
            "full_name": "موظف عقد غير صحيح",
            "hire_date": "2026-12-01",
            "contract_start": "2027-01-01",
            "contract_end": "2026-12-31",
            "basic_salary": "5000",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(HREmployee.objects.filter(full_name="موظف عقد غير صحيح").exists())

    def test_invalid_negative_salary_is_rejected(self):
        response = self.client.post("/api/hr/employees/", {
            "full_name": "موظف مرتب سالب",
            "hire_date": "2026-12-01",
            "basic_salary": "-1",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(HREmployee.objects.filter(full_name="موظف مرتب سالب").count(), 0)

    def test_overnight_attendance_keeps_shift_start_work_date_after_midnight(self):
        employee_response = self.client.post("/api/hr/employees/", {
            "full_name": "موظف وردية ليلية",
            "hire_date": "2026-12-01",
            "basic_salary": "5000",
        }, format="json")
        self.assertEqual(employee_response.status_code, 201, employee_response.data)
        shift_response = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"N-{uuid4().hex[:8]}", "name": "وردية 18 إلى 2",
            "start_time": "18:00", "end_time": "02:00", "ends_next_day": True,
        }, format="json")
        self.assertEqual(shift_response.status_code, 201, shift_response.data)
        payload = {
            "employee_id": employee_response.data["id"],
            "shift_id": shift_response.data["id"],
            "work_date": "2027-01-01",
        }
        with patch("core.hr_views.timezone.now", return_value=datetime(2027, 1, 1, 16, 0, tzinfo=dt_timezone.utc)):
            check_in = self.client.post("/api/hr/attendance/", {**payload, "action": "check_in"}, format="json")
        self.assertEqual(check_in.status_code, 201, check_in.data)
        with patch("core.hr_views.timezone.now", return_value=datetime(2027, 1, 2, 0, 0, tzinfo=dt_timezone.utc)):
            check_out = self.client.post("/api/hr/attendance/", {**payload, "action": "check_out"}, format="json")
        self.assertEqual(check_out.status_code, 200, check_out.data)
        self.assertEqual(check_out.data["work_date"], "2027-01-01")
        self.assertLess(check_out.data["check_in_at"], check_out.data["check_out_at"])

    def test_attendance_rejects_checkout_without_checkin(self):
        employee_response = self.client.post("/api/hr/employees/", {
            "full_name": "موظف بدون حضور", "hire_date": "2026-12-01",
        }, format="json")
        shift_response = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"D-{uuid4().hex[:8]}", "name": "وردية نهارية",
            "start_time": "08:00", "end_time": "16:00", "ends_next_day": False,
        }, format="json")
        response = self.client.post("/api/hr/attendance/", {
            "employee_id": employee_response.data["id"],
            "shift_id": shift_response.data["id"],
            "work_date": "2027-01-01",
            "action": "check_out",
        }, format="json")
        self.assertEqual(response.status_code, 409)

    def test_payroll_period_snapshots_active_employee_salary(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف المرتبات", "hire_date": "2026-12-01", "basic_salary": "7500",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        period = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"2027-01-{uuid4().hex[:4]}",
            "period_start": "2027-01-01", "period_end": "2027-01-31",
        }, format="json")
        self.assertEqual(period.status_code, 201, period.data)
        detail = self.client.get(f"/api/hr/payroll/periods/{period.data['id']}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(len(detail.data["entries"]), 1)
        self.assertEqual(detail.data["entries"][0]["base_salary"], "7500.00")
        approved = self.client.post(f"/api/hr/payroll/periods/{period.data['id']}/", {"action": "approve"}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        posted = self.client.post(f"/api/hr/payroll/periods/{period.data['id']}/", {"action": "post"}, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(posted.data["status"], "posted")

    def test_advance_requires_approval_before_payment_and_tracks_repayment(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف السلفة", "hire_date": "2026-12-01",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        advance = self.client.post("/api/hr/advances/", {
            "employee_id": employee.data["id"], "request_date": "2027-01-01",
            "amount": "3000", "installments": 3, "reason": "ظروف طارئة",
        }, format="json")
        self.assertEqual(advance.status_code, 201, advance.data)
        paid_early = self.client.post(f"/api/hr/advances/{advance.data['id']}/action/", {"action": "pay"}, format="json")
        self.assertEqual(paid_early.status_code, 409)
        approved = self.client.post(f"/api/hr/advances/{advance.data['id']}/action/", {"action": "approve"}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        paid = self.client.post(f"/api/hr/advances/{advance.data['id']}/action/", {"action": "pay"}, format="json")
        self.assertEqual(paid.status_code, 200, paid.data)
        repaid = self.client.post(f"/api/hr/advances/{advance.data['id']}/action/", {"action": "repay", "amount": "3000"}, format="json")
        self.assertEqual(repaid.status_code, 200, repaid.data)
        self.assertEqual(repaid.data["status"], "closed")

    def test_overlapping_approved_leave_is_rejected(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف الإجازة", "hire_date": "2026-12-01",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        first = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "annual",
            "start_date": "2027-01-10", "end_date": "2027-01-15",
        }, format="json")
        second = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "sick",
            "start_date": "2027-01-12", "end_date": "2027-01-16",
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(self.client.post(f"/api/hr/leaves/{first.data['id']}/action/", {"action": "approve"}, format="json").status_code, 200)
        conflict = self.client.post(f"/api/hr/leaves/{second.data['id']}/action/", {"action": "approve"}, format="json")
        self.assertEqual(conflict.status_code, 409)

    def test_overnight_shift_keeps_explicit_next_day_flag_and_duration(self):
        response = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"N-{uuid4().hex[:8]}",
            "name": "وردية ليلية",
            "start_time": "18:00",
            "end_time": "02:00",
            "ends_next_day": True,
            "grace_minutes": 10,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["ends_next_day"])
        self.assertEqual(response.data["duration_minutes"], 480)

    def test_overnight_checkout_after_midnight_uses_previous_shift_work_date(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف الوردية الليلية", "hire_date": "2026-12-01",
        }, format="json")
        shift = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"N-{uuid4().hex[:8]}", "name": "وردية تنتهي بعد منتصف الليل",
            "start_time": "18:00", "end_time": "02:00", "ends_next_day": True,
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        self.assertEqual(shift.status_code, 201, shift.data)

        check_in_time = django_timezone.make_aware(
            datetime(2027, 5, 1, 18, 0), django_timezone.get_current_timezone()
        )
        check_out_time = django_timezone.make_aware(
            datetime(2027, 5, 2, 1, 30), django_timezone.get_current_timezone()
        )
        with patch("core.hr_views.timezone.now", return_value=check_in_time):
            checked_in = self.client.post("/api/hr/attendance/", {
                "action": "check_in", "employee_id": employee.data["id"],
                "shift_id": shift.data["id"], "work_date": "2027-05-01",
            }, format="json")
        self.assertEqual(checked_in.status_code, 201, checked_in.data)

        with patch("core.hr_views.timezone.now", return_value=check_out_time):
            checked_out = self.client.post("/api/hr/attendance/", {
                "action": "check_out", "employee_id": employee.data["id"],
                "shift_id": shift.data["id"], "work_date": "2027-05-02",
            }, format="json")
        self.assertEqual(checked_out.status_code, 200, checked_out.data)
        self.assertEqual(checked_out.data["work_date"], "2027-05-01")
        self.assertIsNotNone(checked_out.data["check_out_at"])

    def test_overnight_shift_cannot_be_implicitly_inferred(self):
        response = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"N-{uuid4().hex[:8]}",
            "name": "وردية بدون تحديد",
            "start_time": "18:00",
            "end_time": "02:00",
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_same_day_shift_must_end_after_start(self):
        response = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"D-{uuid4().hex[:8]}",
            "name": "وردية نهارية",
            "start_time": "08:00",
            "end_time": "16:00",
            "ends_next_day": False,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["ends_next_day"])

    def test_hr_employee_permissions_are_separated_for_view_and_create(self):
        user = get_user_model().objects.create_user(
            username=f"hr-viewer-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        client = self.client.__class__()
        client.force_authenticate(user=user)

        denied = client.get("/api/hr/employees/")
        self.assertEqual(denied.status_code, 403)

        view_permission = Permission.objects.get(
            content_type__app_label="core", codename="view_hremployee"
        )
        user.user_permissions.add(view_permission)
        # DRF's first denied request populates Django's permission cache.
        # Reload the user after changing permissions so the next request sees
        # the persisted grants rather than the stale cached permission set.
        user = get_user_model().objects.get(pk=user.pk)
        client.force_authenticate(user=user)
        self.assertEqual(client.get("/api/hr/employees/").status_code, 200)
        self.assertEqual(client.post("/api/hr/employees/", {
            "full_name": "موظف بصلاحية عرض فقط",
            "hire_date": "2027-01-01",
            "basic_salary": "5000",
        }, format="json").status_code, 403)

        add_permission = Permission.objects.get(
            content_type__app_label="core", codename="add_hremployee"
        )
        user.user_permissions.add(add_permission)
        user = get_user_model().objects.get(pk=user.pk)
        client.force_authenticate(user=user)
        created = client.post("/api/hr/employees/", {
            "full_name": "موظف بصلاحية إضافة",
            "hire_date": "2027-01-01",
            "basic_salary": "5000",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)

    def test_hr_read_permissions_are_scoped_to_their_own_areas(self):
        user = get_user_model().objects.create_user(
            username=f"hr-area-viewer-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        client = self.client.__class__()
        client.force_authenticate(user=user)
        routes = [
            ("/api/hr/employees/", "view_hremployee"),
            ("/api/hr/lookups/departments/", "view_hrdepartment"),
            ("/api/hr/lookups/job-titles/", "view_hrjobtitle"),
            ("/api/hr/lookups/shifts/", "view_hrworkshift"),
            ("/api/hr/attendance/", "view_hrattendancerecord"),
            ("/api/hr/advances/", "view_hradvance"),
            ("/api/hr/penalties/", "view_hrpenalty"),
            ("/api/hr/leaves/", "view_hrleaverequest"),
            ("/api/hr/payroll/periods/", "view_hrpayrollperiod"),
        ]

        for url, _ in routes:
            self.assertEqual(client.get(url).status_code, 403, url)

        for url, codename in routes:
            permission = Permission.objects.get(
                content_type__app_label="core", codename=codename
            )
            user.user_permissions.add(permission)
            user = get_user_model().objects.get(pk=user.pk)
            client.force_authenticate(user=user)
            response = client.get(url)
            self.assertEqual(response.status_code, 200, f"{url}: {response.status_code}")

    def test_lookup_records_can_be_edited_and_deactivated_without_deletion(self):
        created = self.client.post("/api/hr/lookups/departments/", {
            "code": f"DEP-{uuid4().hex[:8]}", "name": "إدارة قبل التعديل",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        department_id = created.data["id"]

        changed = self.client.patch("/api/hr/lookups/departments/", {
            "id": department_id, "name": "إدارة بعد التعديل",
        }, format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["name"], "إدارة بعد التعديل")

        disabled = self.client.patch("/api/hr/lookups/departments/", {
            "id": department_id, "is_active": False, "reason": "إيقاف الإدارة للاختبار",
        }, format="json")
        self.assertEqual(disabled.status_code, 200, disabled.data)
        self.assertFalse(disabled.data["is_active"])
        self.assertTrue(HRDepartment.objects.filter(pk=department_id).exists())
        self.assertFalse(self.client.get("/api/hr/lookups/departments/").data)
        self.assertTrue(HRAuditEvent.objects.filter(
            entity_type="department", entity_id=department_id, action="deactivated",
            reason="إيقاف الإدارة للاختبار",
        ).exists())

    def test_lookup_update_rejects_duplicate_code_and_invalid_shift_times(self):
        first = self.client.post("/api/hr/lookups/job-titles/", {
            "code": f"JOB-{uuid4().hex[:8]}", "name": "وظيفة أولى",
        }, format="json")
        second = self.client.post("/api/hr/lookups/job-titles/", {
            "code": f"JOB-{uuid4().hex[:8]}", "name": "وظيفة ثانية",
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        duplicate = self.client.patch("/api/hr/lookups/job-titles/", {
            "id": second.data["id"], "code": first.data["code"],
        }, format="json")
        self.assertEqual(duplicate.status_code, 400)

        shift = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"SH-{uuid4().hex[:8]}", "name": "وردية اختبار",
            "start_time": "08:00", "end_time": "16:00", "ends_next_day": False,
        }, format="json")
        self.assertEqual(shift.status_code, 201, shift.data)
        invalid = self.client.patch("/api/hr/lookups/shifts/", {
            "id": shift.data["id"], "start_time": "18:00", "end_time": "02:00",
            "ends_next_day": False,
        }, format="json")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(HRWorkShift.objects.get(pk=shift.data["id"]).start_time.strftime("%H:%M"), "08:00")

    def test_attendance_correction_requires_reason_and_writes_audit(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف تصحيح حضور", "hire_date": "2026-12-01",
        }, format="json")
        shift = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"COR-{uuid4().hex[:8]}", "name": "وردية تصحيح",
            "start_time": "08:00", "end_time": "16:00", "ends_next_day": False,
        }, format="json")
        attendance = self.client.post("/api/hr/attendance/", {
            "employee_id": employee.data["id"], "shift_id": shift.data["id"],
            "work_date": "2027-01-01", "action": "check_in",
        }, format="json")
        self.assertEqual(attendance.status_code, 201, attendance.data)

        denied = self.client.post("/api/hr/attendance/", {
            "action": "correct", "attendance_id": attendance.data["id"],
            "check_in_at": "2027-01-01T08:10:00+02:00",
        }, format="json")
        self.assertEqual(denied.status_code, 400)

        corrected = self.client.post("/api/hr/attendance/", {
            "action": "correct", "attendance_id": attendance.data["id"],
            "check_in_at": "2027-01-01T08:10:00+02:00",
            "check_out_at": "2027-01-01T16:05:00+02:00",
            "reason": "تصحيح بناء على سجل البصمة",
        }, format="json")
        self.assertEqual(corrected.status_code, 200, corrected.data)
        self.assertTrue(HRAuditEvent.objects.filter(
            entity_type="attendance", entity_id=attendance.data["id"],
            action="corrected", reason="تصحيح بناء على سجل البصمة",
        ).exists())

        invalid = self.client.post("/api/hr/attendance/", {
            "action": "correct", "attendance_id": attendance.data["id"],
            "check_in_at": "2027-01-01T17:00:00+02:00",
            "check_out_at": "2027-01-01T16:00:00+02:00",
            "reason": "اختبار ترتيب الأوقات",
        }, format="json")
        self.assertEqual(invalid.status_code, 400)

    def test_payroll_periods_reject_overlapping_date_ranges(self):
        first = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"PAY-{uuid4().hex[:8]}",
            "period_start": "2027-01-01", "period_end": "2027-01-31",
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        overlap = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"PAY-{uuid4().hex[:8]}",
            "period_start": "2027-01-20", "period_end": "2027-02-19",
        }, format="json")
        self.assertEqual(overlap.status_code, 409, overlap.data)
        adjacent = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"PAY-{uuid4().hex[:8]}",
            "period_start": "2027-02-01", "period_end": "2027-02-28",
        }, format="json")
        self.assertEqual(adjacent.status_code, 201, adjacent.data)

    def test_payroll_entry_recalculates_net_and_tracks_partial_payment(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف اختبار كشف المرتب", "hire_date": "2026-12-01",
            "basic_salary": "5000.00",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        period = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"PAY-{uuid4().hex[:8]}",
            "period_start": "2027-03-01", "period_end": "2027-03-31",
        }, format="json")
        self.assertEqual(period.status_code, 201, period.data)
        detail = self.client.get(f"/api/hr/payroll/periods/{period.data['id']}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        entry_id = detail.data["entries"][0]["id"]

        changed = self.client.patch(f"/api/hr/payroll/entries/{entry_id}/", {
            "allowances": "500.00", "bonuses": "100.00",
            "attendance_deduction": "50.00", "advance_deduction": "200.00",
        }, format="json")
        self.assertEqual(changed.status_code, 200, changed.data)
        self.assertEqual(changed.data["net_salary"], "5350.00")

        approved = self.client.post(f"/api/hr/payroll/periods/{period.data['id']}/", {
            "action": "approve",
        }, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        posted = self.client.post(f"/api/hr/payroll/periods/{period.data['id']}/", {
            "action": "post",
        }, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)

        # The UI submits the full row, including unchanged salary components.
        # Unchanged fields must not be treated as forbidden post-approval edits.
        paid = self.client.patch(f"/api/hr/payroll/entries/{entry_id}/", {
            "allowances": "500.00", "bonuses": "100.00",
            "attendance_deduction": "50.00", "advance_deduction": "200.00",
            "penalty_deduction": "0.00", "other_deductions": "0.00",
            "paid_amount": "2000.00",
        }, format="json")
        self.assertEqual(paid.status_code, 200, paid.data)
        self.assertEqual(paid.data["payment_status"], "partially_paid")
        self.assertEqual(paid.data["paid_amount"], "2000.00")

        locked = self.client.patch(f"/api/hr/payroll/entries/{entry_id}/", {
            "allowances": "900.00",
        }, format="json")
        self.assertEqual(locked.status_code, 409, locked.data)

    def test_approved_financial_penalty_applies_once_to_draft_payroll(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف خصم المرتب", "hire_date": "2026-12-01",
            "basic_salary": "5000.00",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        period = self.client.post("/api/hr/payroll/periods/", {
            "period_code": f"PEN-{uuid4().hex[:8]}",
            "period_start": "2027-06-01", "period_end": "2027-06-30",
        }, format="json")
        self.assertEqual(period.status_code, 201, period.data)
        penalty = self.client.post("/api/hr/penalties/", {
            "employee_id": employee.data["id"], "penalty_date": "2027-06-10",
            "penalty_type": "deduction", "amount": "250.00",
            "reason": "جزاء معتمد للاختبار",
        }, format="json")
        self.assertEqual(penalty.status_code, 201, penalty.data)
        approved = self.client.post(f"/api/hr/penalties/{penalty.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)

        applied = self.client.post(f"/api/hr/penalties/{penalty.data['id']}/action/", {
            "action": "apply", "period_id": period.data["id"],
        }, format="json")
        self.assertEqual(applied.status_code, 200, applied.data)
        self.assertEqual(applied.data["status"], "applied")
        entry = self.client.get(f"/api/hr/payroll/periods/{period.data['id']}/")
        self.assertEqual(entry.status_code, 200, entry.data)
        self.assertEqual(entry.data["entries"][0]["penalty_deduction"], "250.00")
        self.assertEqual(entry.data["entries"][0]["net_salary"], "4750.00")

        duplicate = self.client.post(f"/api/hr/penalties/{penalty.data['id']}/action/", {
            "action": "apply", "period_id": period.data["id"],
        }, format="json")
        self.assertEqual(duplicate.status_code, 409, duplicate.data)

        warning = self.client.post("/api/hr/penalties/", {
            "employee_id": employee.data["id"], "penalty_date": "2027-06-11",
            "penalty_type": "warning", "amount": "0",
            "reason": "إنذار لا يخصم من المرتب",
        }, format="json")
        self.assertEqual(warning.status_code, 201, warning.data)
        self.client.post(f"/api/hr/penalties/{warning.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        warning_apply = self.client.post(f"/api/hr/penalties/{warning.data['id']}/action/", {
            "action": "apply", "period_id": period.data["id"],
        }, format="json")
        self.assertEqual(warning_apply.status_code, 409, warning_apply.data)

        excessive = self.client.post("/api/hr/penalties/", {
            "employee_id": employee.data["id"], "penalty_date": "2027-06-12",
            "penalty_type": "deduction", "amount": "6000",
            "reason": "خصم يتجاوز صافي المرتب",
        }, format="json")
        self.assertEqual(excessive.status_code, 201, excessive.data)
        self.client.post(f"/api/hr/penalties/{excessive.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        excessive_apply = self.client.post(f"/api/hr/penalties/{excessive.data['id']}/action/", {
            "action": "apply", "period_id": period.data["id"],
        }, format="json")
        self.assertEqual(excessive_apply.status_code, 400, excessive_apply.data)
        self.assertEqual(excessive_apply.data["error"], "قيمة الجزاء تجعل صافي المرتب سالبًا؛ راجع بند المرتب أولًا.")

    def test_leave_requests_reject_paid_unpaid_type_and_prevent_overlapping_approvals(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف اختبار الإجازات", "hire_date": "2026-12-01",
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        unpaid_mismatch = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "unpaid",
            "start_date": "2027-04-01", "end_date": "2027-04-03",
            "paid": True,
        }, format="json")
        self.assertEqual(unpaid_mismatch.status_code, 400, unpaid_mismatch.data)

        first = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "annual",
            "start_date": "2027-04-01", "end_date": "2027-04-05",
            "paid": True,
        }, format="json")
        second = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "sick",
            "start_date": "2027-04-04", "end_date": "2027-04-07",
            "paid": True,
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        approved = self.client.post(f"/api/hr/leaves/{first.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        conflict = self.client.post(f"/api/hr/leaves/{second.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        self.assertEqual(conflict.status_code, 409, conflict.data)

    def test_attendance_checkin_cannot_override_absence_leave_or_holiday(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف منع تعارض الحضور", "hire_date": "2026-12-01",
        }, format="json")
        shift = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"STATE-{uuid4().hex[:8]}", "name": "وردية حالات الحضور",
            "start_time": "08:00", "end_time": "16:00", "ends_next_day": False,
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        self.assertEqual(shift.status_code, 201, shift.data)

        absent = self.client.post("/api/hr/attendance/", {
            "action": "mark_absent", "employee_id": employee.data["id"],
            "shift_id": shift.data["id"], "work_date": "2027-07-01",
            "reason": "غياب موثق",
        }, format="json")
        self.assertEqual(absent.status_code, 201, absent.data)
        checkin_after_absence = self.client.post("/api/hr/attendance/", {
            "action": "check_in", "employee_id": employee.data["id"],
            "shift_id": shift.data["id"], "work_date": "2027-07-01",
        }, format="json")
        self.assertEqual(checkin_after_absence.status_code, 409, checkin_after_absence.data)
        self.assertEqual(
            HRAttendanceRecord.objects.get(pk=absent.data["id"]).attendance_status,
            "absent",
        )

        for status, day in (("leave", "2027-07-02"), ("holiday", "2027-07-03")):
            HRAttendanceRecord.objects.create(
                employee_id=employee.data["id"], shift_id=shift.data["id"],
                work_date=day, attendance_status=status,
            )
            conflict = self.client.post("/api/hr/attendance/", {
                "action": "check_in", "employee_id": employee.data["id"],
                "shift_id": shift.data["id"], "work_date": day,
            }, format="json")
            self.assertEqual(conflict.status_code, 409, conflict.data)
            absence_conflict = self.client.post("/api/hr/attendance/", {
                "action": "mark_absent", "employee_id": employee.data["id"],
                "shift_id": shift.data["id"], "work_date": day,
                "reason": "محاولة تسجيل غياب فوق إجازة أو عطلة",
            }, format="json")
            self.assertEqual(absence_conflict.status_code, 409, absence_conflict.data)

    def test_leave_approval_and_cancellation_audit_before_and_after_states(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف مراجعة الإجازة", "hire_date": "2026-12-01",
        }, format="json")
        leave = self.client.post("/api/hr/leaves/", {
            "employee_id": employee.data["id"], "leave_type": "annual",
            "start_date": "2027-08-10", "end_date": "2027-08-14",
            "paid": True,
        }, format="json")
        self.assertEqual(employee.status_code, 201, employee.data)
        self.assertEqual(leave.status_code, 201, leave.data)

        approved = self.client.post(f"/api/hr/leaves/{leave.data['id']}/action/", {
            "action": "approve",
        }, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        approval_audit = HRAuditEvent.objects.get(
            entity_type="HRLeaveRequest", entity_id=leave.data["id"], action="approve",
        )
        self.assertEqual(approval_audit.before_data["status"], "requested")
        self.assertEqual(approval_audit.after_data["status"], "approved")
        self.assertEqual(approval_audit.after_data["start_date"], "2027-08-10")

        cancelled = self.client.post(f"/api/hr/leaves/{leave.data['id']}/action/", {
            "action": "cancel",
        }, format="json")
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        cancellation_audit = HRAuditEvent.objects.get(
            entity_type="HRLeaveRequest", entity_id=leave.data["id"], action="cancel",
        )
        self.assertEqual(cancellation_audit.before_data["status"], "approved")
        self.assertEqual(cancellation_audit.after_data["status"], "cancelled")

    def test_manual_absence_requires_reason_and_prevents_duplicate_record(self):
        employee = self.client.post("/api/hr/employees/", {
            "full_name": "موظف تسجيل غياب", "hire_date": "2026-12-01",
        }, format="json")
        shift = self.client.post("/api/hr/lookups/shifts/", {
            "code": f"ABS-{uuid4().hex[:8]}", "name": "وردية الغياب",
            "start_time": "08:00", "end_time": "16:00", "ends_next_day": False,
        }, format="json")
        payload = {
            "action": "mark_absent", "employee_id": employee.data["id"],
            "shift_id": shift.data["id"], "work_date": "2027-05-01",
        }
        missing_reason = self.client.post("/api/hr/attendance/", payload, format="json")
        self.assertEqual(missing_reason.status_code, 400)
        marked = self.client.post("/api/hr/attendance/", {
            **payload, "reason": "لم يحضر الموظف الوردية",
        }, format="json")
        self.assertEqual(marked.status_code, 201, marked.data)
        self.assertEqual(marked.data["attendance_status"], "absent")
        duplicate = self.client.post("/api/hr/attendance/", {
            **payload, "reason": "محاولة تسجيل مكررة",
        }, format="json")
        self.assertEqual(duplicate.status_code, 409)
        self.assertTrue(HRAuditEvent.objects.filter(
            entity_type="attendance", entity_id=marked.data["id"],
            action="mark_absent", reason="لم يحضر الموظف الوردية",
        ).exists())
