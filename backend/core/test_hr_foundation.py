from datetime import date, datetime, timezone as dt_timezone
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from .models import HREmployee, HRWorkShift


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
