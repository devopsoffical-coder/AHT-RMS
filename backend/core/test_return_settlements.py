from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from .models import (
    Branch, Customer, CustomerBalanceTransaction, Item, ReturnCalculation,
    ReturnHeader, ReturnLine, StockMovement, Unit, Warehouse,
)
from .services.return_settlements import create_return_settlement, get_return_settlement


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
        self.header = ReturnHeader.objects.create(
            return_no=f"RSR-{self.token}", return_type="sales", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse, request_date=date(2026, 12, 1),
            original_invoice_date=date(2026, 1, 1), no_invoice_reason="اختبار تسوية مرتجع يدوي",
            status="posted", posted_at=timezone.now(), idempotency_key=f"posted-{self.token}",
        )
        self.line = ReturnLine.objects.create(
            return_header=self.header, item=self.item, requested_quantity="3.000",
            accepted_quantity="3.000", rejected_quantity="0.000",
            original_unit_price="20.00", original_unit_cost="8.0000",
        )
        ReturnCalculation.objects.create(
            return_line=self.line, invoice_date_snapshot=date(2026, 1, 1),
            calculation_date=date(2026, 12, 1), elapsed_months=11, applied_tier=11,
            consumption_type="percent", consumption_rate_or_unit="0",
            accepted_gross="60.00", consumption_amount="0.00", customer_due="60.00",
        )
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, return_header=self.header,
            transaction_type="return_credit", amount="60.00", direction=1,
            reference_no=self.header.return_no,
            idempotency_key=f"return:{self.header.pk}:credit",
        )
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
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                [self.account_id],
            )
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("80.00"))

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
                    "quantity": "11", "unit_sale_price": "1",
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
