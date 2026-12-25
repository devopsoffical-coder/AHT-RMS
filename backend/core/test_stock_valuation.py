from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from rest_framework.test import APITestCase

from .models import Branch, Item, StockMovement, Unit, Warehouse


class StockValuationAndLocalDateTests(APITestCase):
    def setUp(self):
        suffix = uuid4().hex[:8].upper()
        user = get_user_model().objects.create_superuser(
            username=f"stock-admin-{suffix}",
            email=f"stock-admin-{suffix}@example.test",
            password="Strong-Stock-Password-2026!",
        )
        self.client.force_authenticate(user=user)
        self.branch = Branch.objects.create(code=f"SB-{suffix}", name="فرع تقييم المخزون")
        self.warehouse = Warehouse.objects.create(
            branch=self.branch, code=f"SW-{suffix}", name="مخزن تقييم المخزون",
        )
        self.unit = Unit.objects.create(code=f"SU-{suffix}", name="قطعة")
        self.item = Item.objects.create(
            code=f"SI-{suffix}", name="صنف تقييم المخزون",
            unit=self.unit, is_active=True, track_lot=False,
        )

    def test_stock_inquiry_returns_weighted_average_cost_and_inventory_value(self):
        StockMovement.objects.create(
            warehouse=self.warehouse, item=self.item, movement_type="purchase_receipt",
            quantity="10.000", direction=1, unit_cost="10.0000",
            reference_no="VALUATION-RECEIPT-1", idempotency_key=f"valuation-r1-{self.item.pk}",
        )
        StockMovement.objects.create(
            warehouse=self.warehouse, item=self.item, movement_type="purchase_receipt",
            quantity="10.000", direction=1, unit_cost="20.0000",
            reference_no="VALUATION-RECEIPT-2", idempotency_key=f"valuation-r2-{self.item.pk}",
        )
        issue = StockMovement.objects.create(
            warehouse=self.warehouse, item=self.item, movement_type="sales_issue",
            quantity="5.000", direction=-1, unit_cost="15.0000",
            reference_no="VALUATION-ISSUE", idempotency_key=f"valuation-issue-{self.item.pk}",
        )

        stock = self.client.get(f"/api/stock/?branch_id={self.branch.pk}&item_id={self.item.pk}")
        self.assertEqual(stock.status_code, 200, stock.data)
        self.assertEqual(len(stock.data), 1)
        self.assertEqual(stock.data[0]["on_hand_quantity"], "15.000")
        self.assertEqual(stock.data[0]["stock_value"], "225.00")
        self.assertEqual(stock.data[0]["average_unit_cost"], "15.0000")

        movements = self.client.get(f"/api/stock/movements/?item_id={self.item.pk}")
        self.assertEqual(movements.status_code, 200, movements.data)
        issue_row = next(row for row in movements.data if row["id"] == issue.pk)
        self.assertEqual(issue_row["signed_quantity"], "-5.000")
        self.assertEqual(issue_row["movement_value"], "-75.00")

    def test_stock_movement_date_filter_uses_cairo_local_calendar_day(self):
        item = Item.objects.create(
            code=f"SD-{uuid4().hex[:8].upper()}", name="صنف اختبار حدود اليوم",
            unit=self.unit, is_active=True, track_lot=False,
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO stock_movements
                  (warehouse_id, item_id, movement_type, quantity, direction,
                   unit_cost, reference_no, idempotency_key, created_at)
                VALUES (%s, %s, 'purchase_receipt', 1.000, 1, 5.0000,
                        'CAIRO-MIDNIGHT', %s, %s)
                RETURNING id
                """,
                [self.warehouse.pk, item.pk, f"cairo-midnight-{item.pk}",
                 datetime(2026, 12, 24, 22, 30, tzinfo=timezone.utc)],
            )
            movement_id = cursor.fetchone()[0]

        response = self.client.get(
            f"/api/stock/movements/?date_from=2026-12-25&date_to=2026-12-25&item_id={item.pk}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["reference_no"], "CAIRO-MIDNIGHT")
