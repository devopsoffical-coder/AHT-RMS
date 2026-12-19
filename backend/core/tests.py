from datetime import date
from uuid import uuid4

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase

from .models import (
    Branch, Customer, Item, ReturnHeader, ReturnLine, SalesInvoice,
    SalesInvoiceLine, Unit, Warehouse,
)


class PostgreSQLSchemaSmokeTests(TransactionTestCase):
    reset_sequences = True

    def test_expected_schema_tables_and_views_exist(self):
        with connection.cursor() as cursor:
            names = {entry.name for entry in connection.introspection.get_table_list(cursor)}
        expected = {
            "branches", "warehouses", "customers", "suppliers", "items",
            "item_consumption_rules", "item_consumption_tiers", "sales_invoices",
            "sales_invoice_lines", "purchase_invoices", "purchase_invoice_lines",
            "return_headers", "return_lines", "return_calculations",
            "customer_balance_transactions", "customer_credit_usages",
            "customer_refunds", "stock_movements", "audit_logs",
            "v_customer_credit_balances", "v_stock_balances",
        }
        self.assertTrue(expected.issubset(names), f"Missing schema objects: {sorted(expected - names)}")

    def setUp(self):
        # These tables are intentionally unmanaged by Django, so TransactionTestCase
        # does not flush them between tests. Use isolated unique fixture codes.
        self.token = uuid4().hex[:10].upper()
        self.branch = Branch.objects.create(code=f"B1-{self.token}", name="Main Branch")
        self.other_branch = Branch.objects.create(code=f"B2-{self.token}", name="Other Branch")
        self.warehouse = Warehouse.objects.create(
            branch=self.branch, code=f"W1-{self.token}", name="Main Warehouse"
        )
        self.other_warehouse = Warehouse.objects.create(
            branch=self.other_branch, code=f"W2-{self.token}", name="Other Warehouse"
        )
        self.customer = Customer.objects.create(code=f"C-{self.token}", name="Test Customer")
        unit = Unit.objects.create(code=f"U-{self.token}", name="Piece")
        self.item = Item.objects.create(code=f"I-{self.token}", name="Test Item", unit=unit)
        self.invoice = SalesInvoice.objects.create(
            invoice_no=f"SI-{self.token}", customer=self.customer, branch=self.branch,
            invoice_date=date(2026, 1, 10), status="posted", total_amount="100.00",
        )
        self.invoice_line = SalesInvoiceLine.objects.create(
            invoice=self.invoice, item=self.item, quantity="5.000", unit_price="20.00",
        )

    def create_return(self, **overrides):
        values = {
            "return_no": f"SR-{self.token}",
            "return_type": "sales",
            "customer": self.customer,
            "original_sales_invoice": self.invoice,
            "branch": self.branch,
            "request_date": date(2026, 2, 10),
        }
        values.update(overrides)
        return ReturnHeader.objects.create(**values)

    def test_return_cannot_use_warehouse_from_another_branch(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_return(warehouse=self.other_warehouse)

    def test_return_quantity_cannot_exceed_original_invoice_line(self):
        header = self.create_return()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnLine.objects.create(
                    return_header=header,
                    item=self.item,
                    original_invoice_line_id=self.invoice_line.pk,
                    requested_quantity="5.001",
                    original_unit_price="20.00",
                )

    def test_return_line_requires_original_invoice_price_snapshot(self):
        header = self.create_return()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnLine.objects.create(
                    return_header=header,
                    item=self.item,
                    original_invoice_line_id=self.invoice_line.pk,
                    requested_quantity="1.000",
                    original_unit_price="19.99",
                )
