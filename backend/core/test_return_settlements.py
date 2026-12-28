from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from .models import (
    Branch, Customer, CustomerBalanceTransaction, Item, ItemConsumptionRule,
    ItemConsumptionTier, ReturnCalculation,
    ReturnHeader, ReturnLine, StockMovement, Unit, Warehouse,
)
from .services.return_settlements import create_return_settlement, get_return_settlement
from .services.returns import approve_return, calculate_return, inspect_return_line, post_return, use_customer_credit


class ReturnSettlementServiceTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.token = uuid4().hex[:10].upper()
        self.branch = Branch.objects.create(code=f"RSB-{self.token}", name="Settlement Branch")
        self.warehouse = Warehouse.objects.create(
            branch=self.branch, code=f"RSW-{self.token}", name="Settlement Warehouse"
        )
        self.customer = Customer.objects.create(code=f"RSC-{self.token}", name="Settlement Customer")
        unit = Unit.objects.create(code=f"RSU-{self.token}", name="Piece")
        self.item = Item.objects.create(code=f"RSI-{self.token}", name="Replacement Item", unit=unit)
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 12, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="0.0000",
        )
        self.header = ReturnHeader.objects.create(
            return_no=f"RSR-{self.token}", return_type="sales", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse, request_date=date(2026, 12, 1),
            original_invoice_date=date(2026, 12, 1), no_invoice_reason="اختبار تسوية مرتجع يدوي",
        )
        self.line = ReturnLine.objects.create(
            return_header=self.header, item=self.item, requested_quantity="3.000",
            original_unit_price="20.00", original_unit_cost="8.0000",
        )
        inspect_return_line(
            return_id=self.header.pk, line_id=self.line.pk,
            accepted_quantity=Decimal("3.000"), rejected_quantity=Decimal("0.000"),
        )
        calculate_return(return_id=self.header.pk, calculation_date=date(2026, 12, 1))
        approve_return(return_id=self.header.pk)
        post_return(return_id=self.header.pk, idempotency_key=f"posted-{self.token}")
        StockMovement.objects.create(
            warehouse=self.warehouse, item=self.item, movement_type="purchase_receipt",
            quantity="10.000", direction=1, unit_cost="5.0000",
            reference_no=f"OPEN-{self.token}", idempotency_key=f"opening-stock-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 100.00, TRUE)
                RETURNING id
                """,
                [f"RSA-{self.token}", "Settlement Cashbox"],
            )
            self.account_id = cursor.fetchone()[0]

    def test_settlement_schema_and_balance_view_exist(self):
        with connection.cursor() as cursor:
            names = {entry.name for entry in connection.introspection.get_table_list(cursor)}
        self.assertTrue({
            "return_settlements", "return_settlement_goods_lines",
            "return_settlement_cash_movements", "v_financial_account_balances",
        }.issubset(names))

    def test_mixed_cash_and_replacement_goods_keeps_remainder_as_customer_credit(self):
        result = create_return_settlement(
            return_id=self.header.pk, cash_amount=Decimal("20"),
            financial_account_id=self.account_id,
            goods_lines=[{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "2.000", "unit_sale_price": "10.00",
            }],
            idempotency_key=f"settle-{self.token}",
        )
        self.assertEqual(result["cash_amount"], "20.00")
        self.assertEqual(result["goods_amount"], "20.00")
        self.assertEqual(result["remaining_credit"], "20.00")
        self.assertEqual(len(result["goods_lines"]), 1)
        self.assertEqual(len(result["cash_movements"]), 1)
        balance = sum(
            (Decimal(amount) * direction for amount, direction in
             CustomerBalanceTransaction.objects.filter(customer=self.customer).values_list("amount", "direction")),
            Decimal("0"),
        )
        self.assertEqual(balance, Decimal("20.00"))
        customer_movements = list(
            CustomerBalanceTransaction.objects.filter(customer=self.customer).order_by("pk")
        )
        self.assertEqual(
            [(row.transaction_type, row.amount, row.direction) for row in customer_movements],
            [
                ("return_credit", Decimal("60.00"), 1),
                ("cash_refund", Decimal("20.00"), -1),
                ("purchase_use", Decimal("20.00"), -1),
            ],
        )
        self.assertTrue(all(row.return_header_id == self.header.pk for row in customer_movements))
        stock_movements = list(StockMovement.objects.filter(return_header=self.header).order_by("pk"))
        self.assertEqual(len(stock_movements), 2)
        replacement_issue = stock_movements[-1]
        self.assertEqual(replacement_issue.movement_type, "sales_issue")
        self.assertEqual(replacement_issue.direction, -1)
        self.assertEqual(replacement_issue.quantity, Decimal("2.000"))
        self.assertEqual(replacement_issue.reference_no, f"{result['voucher_no']}-GOODS-001")
        self.assertEqual(result["cash_movements"][0]["amount"], "20.00")
        self.assertEqual(result["cash_movements"][0]["account_id"], self.account_id)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                [self.account_id],
            )
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("80.00"))
            cursor.execute(
                "SELECT COUNT(*) FROM return_settlement_cash_movements WHERE settlement_id = %s",
                [result["id"]],
            )
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_settlement_is_idempotent_for_same_key(self):
        payload = {
            "return_id": self.header.pk, "cash_amount": Decimal("10"),
            "financial_account_id": self.account_id, "goods_lines": [],
            "idempotency_key": f"same-{self.token}",
        }
        first = create_return_settlement(**payload)
        second = create_return_settlement(**payload)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(get_return_settlement(return_id=self.header.pk)["id"], first["id"])
        payload["cash_amount"] = Decimal("11")
        with self.assertRaisesMessage(ValidationError, "بيانات تسوية مختلفة"):
            create_return_settlement(**payload)

    def test_full_cash_refund_retry_does_not_require_cashbox_balance(self):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE financial_accounts SET opening_balance = 60 WHERE id = %s", [self.account_id])
        payload = {
            "return_id": self.header.pk, "cash_amount": Decimal("60.00"),
            "financial_account_id": self.account_id, "goods_lines": [],
            "idempotency_key": f"full-cash-{self.token}",
        }
        first = create_return_settlement(**payload)
        retry = create_return_settlement(**payload)
        self.assertEqual(first["id"], retry["id"])
        self.assertEqual(first["remaining_credit"], "0.00")
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id = %s", [self.account_id])
            self.assertEqual(cursor.fetchone()[0], Decimal("0.00"))
            cursor.execute("SELECT COUNT(*) FROM return_settlement_cash_movements WHERE settlement_id = %s", [first["id"]])
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_opening_receivable_cannot_fund_a_return_settlement(self):
        self.customer.opening_balance = Decimal("100.00")
        self.customer.save(update_fields=["opening_balance"])
        use_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("55.00"),
            document_reference=f"PRIOR-USE-{self.token}",
            idempotency_key=f"prior-use-{self.token}",
        )
        with self.assertRaisesMessage(ValidationError, "رصيد العميل المتاح أقل"):
            create_return_settlement(
                return_id=self.header.pk, cash_amount=Decimal("10.00"),
                financial_account_id=self.account_id, goods_lines=[],
                idempotency_key=f"debt-not-credit-{self.token}",
            )
        self.assertIsNone(get_return_settlement(return_id=self.header.pk))

    def test_cash_and_goods_cannot_exceed_return_entitlement(self):
        with self.assertRaises(ValidationError):
            create_return_settlement(
                return_id=self.header.pk, cash_amount=Decimal("50"),
                financial_account_id=self.account_id,
                goods_lines=[{
                    "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                    "quantity": "2", "unit_sale_price": "10",
                }],
                idempotency_key=f"over-{self.token}",
            )
        self.assertIsNone(get_return_settlement(return_id=self.header.pk))

    def test_cash_refund_cannot_exceed_cashbox_balance(self):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE financial_accounts SET opening_balance = 5 WHERE id = %s", [self.account_id])
        with self.assertRaises(ValidationError):
            create_return_settlement(
                return_id=self.header.pk, cash_amount=Decimal("10"),
                financial_account_id=self.account_id, goods_lines=[],
                idempotency_key=f"cash-balance-{self.token}",
            )
        self.assertIsNone(get_return_settlement(return_id=self.header.pk))

    def test_replacement_goods_cannot_exceed_available_stock(self):
        with self.assertRaises(ValidationError):
            create_return_settlement(
                return_id=self.header.pk, cash_amount=Decimal("0"),
                financial_account_id=None,
                goods_lines=[{
                    "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                    "quantity": "14", "unit_sale_price": "1",
                }],
                idempotency_key=f"stock-{self.token}",
            )
        self.assertIsNone(get_return_settlement(return_id=self.header.pk))

    def test_replacement_warehouse_must_belong_to_return_branch(self):
        other_branch = Branch.objects.create(code=f"RSX-{self.token}", name="Other Branch")
        other_warehouse = Warehouse.objects.create(
            branch=other_branch, code=f"RSY-{self.token}", name="Other Warehouse"
        )
        with self.assertRaises(ValidationError):
            create_return_settlement(
                return_id=self.header.pk, cash_amount=Decimal("0"),
                financial_account_id=None,
                goods_lines=[{
                    "item_id": self.item.pk, "warehouse_id": other_warehouse.pk,
                    "quantity": "1", "unit_sale_price": "1",
                }],
                idempotency_key=f"branch-{self.token}",
            )
        self.assertIsNone(get_return_settlement(return_id=self.header.pk))


    def test_replacement_goods_rejects_non_integer_identifiers_without_side_effects(self):
        invalid_lines = [
            {"item_id": True, "warehouse_id": self.warehouse.pk,
             "quantity": "1", "unit_sale_price": "1"},
            {"item_id": 1.5, "warehouse_id": self.warehouse.pk,
             "quantity": "1", "unit_sale_price": "1"},
            {"item_id": self.item.pk, "warehouse_id": 1.5,
             "quantity": "1", "unit_sale_price": "1"},
        ]
        for index, goods_line in enumerate(invalid_lines):
            with self.subTest(goods_line=goods_line):
                with self.assertRaises(ValidationError):
                    create_return_settlement(
                        return_id=self.header.pk, cash_amount=Decimal("0"),
                        financial_account_id=None, goods_lines=[goods_line],
                        idempotency_key=f"invalid-id-{index}-{self.token}",
                    )
                self.assertIsNone(get_return_settlement(return_id=self.header.pk))

    def test_goods_only_settlement_is_idempotent_and_rejects_changed_quantity(self):
        payload = {
            "return_id": self.header.pk,
            "cash_amount": Decimal("0"),
            "financial_account_id": None,
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "1.000", "unit_sale_price": "10.00",
            }],
            "idempotency_key": f"goods-only-{self.token}",
        }
        first = create_return_settlement(**payload)
        repeated = create_return_settlement(**payload)
        self.assertEqual(first["id"], repeated["id"])
        self.assertEqual(first["cash_amount"], "0.00")
        self.assertEqual(first["goods_amount"], "10.00")
        self.assertEqual(first["remaining_credit"], "50.00")
        self.assertEqual(repeated["cash_movements"], [])
        self.assertEqual(len(repeated["goods_lines"]), 1)

        payload["goods_lines"][0]["quantity"] = "2.000"
        with self.assertRaisesMessage(ValidationError, "بيانات تسوية مختلفة"):
            create_return_settlement(**payload)
        self.assertEqual(get_return_settlement(return_id=self.header.pk)["id"], first["id"])

    def _detailed_report(self, query):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .detailed_reports import DetailedReturnsReportAPIView

        user, _ = get_user_model().objects.get_or_create(
            username=f"report-{self.token}",
            defaults={"email": f"report-{self.token}@example.test", "is_staff": True, "is_superuser": True},
        )
        request = APIRequestFactory().get("/api/reports/returns/detailed/", query)
        force_authenticate(request, user=user)
        return DetailedReturnsReportAPIView.as_view()(request)

    def test_detailed_consumption_report_returns_calculation_snapshots_and_filters_dates(self):
        response = self._detailed_report({
            "mode": "consumption", "date_from": "2026-12-01",
            "date_to": "2026-12-01", "branch_id": str(self.branch.pk),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["rows"]), 1)
        row = response.data["rows"][0]
        self.assertEqual(row[0], self.header.return_no)
        self.assertEqual(row[2], self.customer.name)
        self.assertEqual(row[5], self.item.name)
        self.assertEqual(row[6], "3.000")
        self.assertEqual(row[10], "60.00")
        self.assertEqual(row[11], "0.00")
        self.assertEqual(row[12], "60.00")

        outside_range = self._detailed_report({
            "mode": "consumption", "date_from": "2026-12-02",
            "date_to": "2026-12-03", "branch_id": str(self.branch.pk),
        })
        self.assertEqual(outside_range.status_code, 200)
        self.assertEqual(outside_range.data["rows"], [])

    def test_detailed_settlement_report_marks_fully_settled_return(self):
        create_return_settlement(
            return_id=self.header.pk, cash_amount=Decimal("60.00"),
            financial_account_id=self.account_id, goods_lines=[],
            idempotency_key=f"report-full-settlement-{self.token}",
        )
        response = self._detailed_report({
            "mode": "settlement", "date_from": "2026-12-01",
            "date_to": "2026-12-01", "branch_id": str(self.branch.pk),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["rows"]), 1)
        self.assertEqual(response.data["rows"][0][8], "0.00")
        self.assertEqual(response.data["rows"][0][9], "تمت التسوية")

    def test_detailed_settlement_report_reconciles_cash_goods_and_remaining_credit(self):
        settlement = create_return_settlement(
            return_id=self.header.pk, cash_amount=Decimal("10.00"),
            financial_account_id=self.account_id, goods_lines=[],
            idempotency_key=f"report-settlement-{self.token}",
        )
        response = self._detailed_report({
            "mode": "settlement", "date_from": "2026-12-01",
            "date_to": "2026-12-01", "branch_id": str(self.branch.pk),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["rows"]), 1)
        row = response.data["rows"][0]
        self.assertEqual(row[0], self.header.return_no)
        self.assertEqual(row[4], "60.00")
        self.assertEqual(row[5], settlement["voucher_no"])
        self.assertEqual(row[6], "10.00")
        self.assertEqual(row[7], "0.00")
        self.assertEqual(row[8], "50.00")
        self.assertEqual(row[9], "تسوية جزئية")
