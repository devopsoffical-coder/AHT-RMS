from uuid import uuid4

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from .models import Branch, Customer, Item, Unit, Warehouse


class InvoiceManagementApiTests(APITestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username=f"invoice-api-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        self.client.force_authenticate(user=user)
        suffix = uuid4().hex[:8]
        self.branch = Branch.objects.create(code=f"B-{suffix}", name="فرع اختبار الفواتير")
        self.warehouse = Warehouse.objects.create(branch=self.branch, code=f"W-{suffix}", name="مخزن اختبار الفواتير")
        self.customer = Customer.objects.create(
            code=f"C-{suffix}", name="عميل اختبار الفواتير",
            phone="", address="", opening_balance=0,
        )
        self.unit = Unit.objects.create(code=f"U-{suffix}", name="قطعة")
        self.item = Item.objects.create(
            code=f"I-{suffix}", name="صنف اختبار الفاتورة",
            unit=self.unit, is_active=True, track_lot=False,
        )

    def test_sales_invoice_draft_gets_automatic_number_and_calculated_total(self):
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "2.500",
                "unit_price": "12.40",
            }],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertRegex(response.data["invoice_no"], r"^SI-\d{6}$")
        self.assertEqual(response.data["status"], "draft")
        self.assertEqual(response.data["total_amount"], "31.00000")
        self.assertEqual(response.data["line_count"], 1)

    def test_draft_invoice_can_be_cancelled_without_posting(self):
        created = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "1",
                "unit_price": "10.00",
            }],
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        cancelled = self.client.post(
            f"/api/invoice-management/sales/{created.data['id']}/cancel/",
            {}, format="json",
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        self.assertEqual(cancelled.data["status"], "cancelled")

    def test_sales_invoice_rejects_empty_lines(self):
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "customer_id": self.customer.pk,
            "lines": [],
        }, format="json")
        self.assertEqual(response.status_code, 400)
