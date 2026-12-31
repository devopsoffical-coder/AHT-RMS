from datetime import date
from decimal import Decimal
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext

from .models import (
    AuditLog, Branch, Customer, CustomerBalanceTransaction, Item, ItemConsumptionRule,
    ItemConsumptionTier, PurchaseInvoice, PurchaseInvoiceLine, ReturnCalculation, ReturnHeader,
    ReturnLine, SalesInvoice, SalesInvoiceLine, StockMovement, Supplier, SupplierBalanceTransaction,
    SupplierCreditSettlement, SupplierRefund, CustomerCreditUsage, CustomerRefund, Unit, Warehouse,
)
from .services.returns import (
    approve_return, calculate_return, customer_available_credit, supplier_source_quantity,
    inspect_return_line, post_return, refund_customer_credit, use_customer_credit,
    refund_supplier_credit, supplier_available_credit, use_supplier_credit,
    receive_supplier_credit_settlement,
)


class SupplierReturnSourceUnitTests(SimpleTestCase):
    def test_mixed_supplier_line_counts_only_selected_supplier(self):
        source = SimpleNamespace(
            return_header=SimpleNamespace(return_type="sales", status="posted"),
            accepted_quantity=Decimal("5"), pieces=MagicMock(), item=MagicMock(),
        )
        accepted = source.pieces.filter.return_value
        accepted.count.return_value = 5
        accepted.filter.return_value.count.return_value = 2
        source.item.supplier_links.filter.return_value.exists.return_value = True
        self.assertEqual(supplier_source_quantity(source, 17), Decimal("2"))
        accepted.filter.assert_called_once_with(supplier_id=17)

    def test_incomplete_piece_inspection_is_not_eligible(self):
        source = SimpleNamespace(
            return_header=SimpleNamespace(return_type="sales", status="posted"),
            accepted_quantity=Decimal("5"), pieces=MagicMock(), item=MagicMock(),
        )
        source.pieces.filter.return_value.count.return_value = 4
        self.assertEqual(supplier_source_quantity(source, 17), Decimal("0"))
        source.item.supplier_links.filter.assert_not_called()


class PostgreSQLSchemaSmokeTests(TransactionTestCase):
    reset_sequences = True

    def test_policy_accepts_date_ten_years_before_active_policy(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ConsumptionPolicyAPIView

        unit = Unit.objects.create(code=f"POL-{uuid4().hex[:10]}", name="Policy unit")
        item = Item.objects.create(code=f"POL-{uuid4().hex[:10]}", name="Policy item", unit=unit)
        current = ItemConsumptionRule.objects.create(item=item, effective_from=date(2026, 1, 1), is_active=True)
        tiers = [{"month_number": m, "value_type": "percent", "value": "10"} for m in range(1, 13)]
        factory = APIRequestFactory()
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser(
            username=f"policy-admin-{uuid4().hex[:10]}", email="", password="test-password"
        )

        def save(d, end=None, policy_id=None):
            req = factory.post("/api/consumption-policies/", {
                "item_id": item.pk, "effective_from": d, "effective_to": end, "policy_id": policy_id, "tiers": tiers,
            }, format="json")
            force_authenticate(req, user=admin)
            return ConsumptionPolicyAPIView.as_view()(req)

        response = save("2016-01-01", "2019-12-31")
        self.assertEqual(response.status_code, 201, response.data)
        historical = ItemConsumptionRule.objects.get(pk=response.data["id"])
        self.assertEqual(historical.effective_to, date(2019, 12, 31))
        self.assertFalse(historical.is_active)
        current.refresh_from_db()
        self.assertTrue(current.is_active)
        response = save("2019-12-31", "2020-12-31")
        self.assertEqual(response.status_code, 400, response.data)
        response = save("2020-01-01", "2025-12-31")
        self.assertEqual(response.status_code, 201, response.data)
        middle = ItemConsumptionRule.objects.get(pk=response.data["id"])
        response = save("2016-01-01", "2019-12-31", historical.pk)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["id"], historical.pk)
        response = save("2016-01-01", "2026-01-01", historical.pk)
        self.assertEqual(response.status_code, 400, response.data)
        response = save("2016-01-01", "2015-12-31", historical.pk)
        self.assertEqual(response.status_code, 400, response.data)
        historical.refresh_from_db()
        self.assertEqual(historical.effective_to, date(2019, 12, 31))
        middle.refresh_from_db()
        self.assertEqual(middle.effective_to, date(2025, 12, 31))
        self.assertEqual(ItemConsumptionRule.objects.filter(item=item, is_active=True).count(), 1)
        from .models import AuditLog
        logs = AuditLog.objects.filter(entity_type="consumption_policy", entity_id=historical.pk).order_by("created_at")
        self.assertEqual(logs.count(), 2)
        self.assertIsNone(logs.first().details["before"])
        self.assertEqual(logs.last().details["actor"], admin.username)
        self.assertEqual(logs.last().details["before"]["effective_to"], "2019-12-31")
        req = factory.get("/api/consumption-policies/")
        force_authenticate(req, user=admin)
        response = ConsumptionPolicyAPIView.as_view()(req)
        row = next(x for x in response.data if x["id"] == historical.pk)
        self.assertEqual(len(row["history"]), 2)
        self.assertEqual(row["history"][0]["user"], admin.username)

    def test_expected_schema_tables_and_views_exist(self):
        with connection.cursor() as cursor:
            names = {entry.name for entry in connection.introspection.get_table_list(cursor)}
        expected = {
            "branches", "warehouses", "customers", "suppliers", "items",
            "item_consumption_rules", "item_consumption_tiers", "sales_invoices",
            "sales_invoice_lines", "purchase_invoices", "purchase_invoice_lines",
            "return_headers", "return_lines", "return_calculations",
            "customer_balance_transactions", "customer_credit_usages",
            "customer_refunds", "supplier_balance_transactions", "supplier_credit_settlements",
            "supplier_refunds", "stock_movements", "audit_logs",
            "v_customer_credit_balances", "v_supplier_credit_balances", "v_stock_balances",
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
            invoice=self.invoice, item=self.item, quantity="5.000", unit_price="20.00", original_unit_cost="7.5000",
        )

    def test_invoice_posting_rejects_mismatched_total_without_side_effects(self):
        from .services.invoices import post_invoice

        supplier = Supplier.objects.create(code=f"TOTAL-{self.token}", name="Supplier")
        for kind, model, line_model, party_field, party, price_field in (
            ("sales", SalesInvoice, SalesInvoiceLine, "customer", self.customer, "unit_price"),
            ("purchase", PurchaseInvoice, PurchaseInvoiceLine, "supplier", supplier, "unit_cost"),
        ):
            with self.subTest(kind=kind):
                invoice = model.objects.create(
                    invoice_no=f"TOTAL-{kind}-{self.token}", branch=self.branch,
                    warehouse=self.warehouse, invoice_date=date(2026, 2, 1),
                    status="draft", total_amount="1.00", **{party_field: party},
                )
                line_model.objects.create(
                    invoice=invoice, item=self.item, quantity="2.000",
                    **{price_field: "10.00"},
                )
                with self.assertRaisesMessage(ValidationError, "إجمالي الفاتورة لا يطابق"):
                    post_invoice(invoice_type=kind, invoice_id=invoice.pk,
                                 idempotency_key=f"bad-total-{kind}-{self.token}")
                invoice.refresh_from_db()
                self.assertEqual(invoice.status, "draft")
                self.assertFalse(StockMovement.objects.filter(reference_no=invoice.invoice_no).exists())
                with connection.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM invoice_party_ledger WHERE reference_no = %s",
                                   [invoice.invoice_no])
                    self.assertEqual(cursor.fetchone()[0], 0)

    def test_invoice_posting_rejects_duplicate_items_without_side_effects(self):
        from .services.invoices import post_invoice

        supplier = Supplier.objects.create(code=f"DUP-{self.token}", name="Supplier")
        for kind, model, line_model, party_field, party, price_field in (
            ("sales", SalesInvoice, SalesInvoiceLine, "customer", self.customer, "unit_price"),
            ("purchase", PurchaseInvoice, PurchaseInvoiceLine, "supplier", supplier, "unit_cost"),
        ):
            with self.subTest(kind=kind):
                invoice = model.objects.create(
                    invoice_no=f"DUP-{kind}-{self.token}", branch=self.branch,
                    warehouse=self.warehouse, invoice_date=date(2026, 2, 1),
                    status="draft", total_amount="20.00", **{party_field: party},
                )
                for _ in range(2):
                    line_model.objects.create(invoice=invoice, item=self.item, quantity="1",
                                              **{price_field: "10.00"})
                with self.assertRaisesMessage(ValidationError, "لا يمكن تكرار الصنف"):
                    post_invoice(invoice_type=kind, invoice_id=invoice.pk,
                                 idempotency_key=f"dup-{kind}-{self.token}")
                invoice.refresh_from_db()
                self.assertEqual(invoice.status, "draft")
                self.assertFalse(StockMovement.objects.filter(reference_no=invoice.invoice_no).exists())
                with connection.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM invoice_party_ledger WHERE reference_no = %s",
                                   [invoice.invoice_no])
                    self.assertEqual(cursor.fetchone()[0], 0)

    def test_invoice_posting_rounds_fractional_quantity_total_half_up(self):
        from .services.invoices import post_invoice

        supplier = Supplier.objects.create(code=f"ROUND-{self.token}", name="Supplier")
        invoice = PurchaseInvoice.objects.create(
            invoice_no=f"ROUND-{self.token}", supplier=supplier, branch=self.branch,
            warehouse=self.warehouse, invoice_date=date(2026, 2, 1),
            status="draft", total_amount="1.01",
        )
        PurchaseInvoiceLine.objects.create(invoice=invoice, item=self.item,
                                           quantity="0.100", unit_cost="10.05")
        post_invoice(invoice_type="purchase", invoice_id=invoice.pk,
                     idempotency_key=f"round-{self.token}")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "posted")
        self.assertEqual(invoice.total_amount, Decimal("1.01"))

    def test_negative_purchase_cost_cannot_post_stock_or_party_ledger(self):
        from .services.invoices import post_invoice

        supplier = Supplier.objects.create(code=f"NEG-{self.token}", name="Supplier")
        invoice = PurchaseInvoice.objects.create(
            invoice_no=f"PI-NEG-{self.token}", supplier=supplier,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 2, 1), status="draft", total_amount="0.00",
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            PurchaseInvoiceLine.objects.create(
                invoice=invoice, item=self.item, quantity="1.000", unit_cost="-7.50",
            )
            post_invoice(invoice_type="purchase", invoice_id=invoice.pk,
                         idempotency_key=f"negative-cost-{self.token}")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "draft")
        self.assertFalse(StockMovement.objects.filter(reference_no=invoice.invoice_no).exists())
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM invoice_party_ledger WHERE purchase_invoice_id = %s",
                           [invoice.pk])
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_sales_and_purchase_invoice_posting_is_atomic_and_idempotent(self):
        from .services.invoices import post_invoice

        supplier = Supplier.objects.create(
            code=f"INV-SUP-{self.token}", name="Invoice Supplier",
        )
        purchase = PurchaseInvoice.objects.create(
            invoice_no=f"PI-POST-{self.token}", supplier=supplier,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 2, 1), status="draft", total_amount="75.00",
        )
        PurchaseInvoiceLine.objects.create(
            invoice=purchase, item=self.item, quantity="10.000", unit_cost="7.50",
        )
        posted_purchase = post_invoice(
            invoice_type="purchase", invoice_id=purchase.pk,
            idempotency_key=f"purchase-post-{self.token}",
        )
        retry_purchase = post_invoice(
            invoice_type="purchase", invoice_id=purchase.pk,
            idempotency_key=f"purchase-post-{self.token}",
        )
        self.assertEqual(posted_purchase.pk, retry_purchase.pk)
        self.assertEqual(StockMovement.objects.filter(
            idempotency_key=f"invoice:purchase:{purchase.pk}:line:{purchase.lines.get().pk}:stock",
        ).count(), 1)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT debit, credit FROM invoice_party_ledger WHERE idempotency_key = %s",
                [f"invoice-party:purchase:{purchase.pk}"],
            )
            self.assertEqual(cursor.fetchone(), (Decimal("0.00"), Decimal("75.00")))

        sale = SalesInvoice.objects.create(
            invoice_no=f"SI-POST-{self.token}", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 2, 2), status="draft", total_amount="48.00",
        )
        sale_line = SalesInvoiceLine.objects.create(
            invoice=sale, item=self.item, quantity="4.000", unit_price="12.00",
        )
        post_invoice(
            invoice_type="sales", invoice_id=sale.pk,
            idempotency_key=f"sales-post-{self.token}",
        )
        post_invoice(
            invoice_type="sales", invoice_id=sale.pk,
            idempotency_key=f"sales-post-{self.token}",
        )
        sale_line.refresh_from_db()
        self.assertEqual(sale_line.original_unit_cost, Decimal("7.5000"))
        self.assertEqual(StockMovement.objects.filter(
            idempotency_key=f"invoice:sales:{sale.pk}:line:{sale_line.pk}:stock",
        ).count(), 1)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT debit, credit FROM invoice_party_ledger WHERE idempotency_key = %s",
                [f"invoice-party:sales:{sale.pk}"],
            )
            self.assertEqual(cursor.fetchone(), (Decimal("48.00"), Decimal("0.00")))

        insufficient = SalesInvoice.objects.create(
            invoice_no=f"SI-LOW-{self.token}", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 2, 3), status="draft", total_amount="84.00",
        )
        insufficient_line = SalesInvoiceLine.objects.create(
            invoice=insufficient, item=self.item, quantity="12.000", unit_price="7.00",
        )
        with self.assertRaisesMessage(ValidationError, "الرصيد غير كافٍ"):
            post_invoice(
                invoice_type="sales", invoice_id=insufficient.pk,
                idempotency_key=f"sales-low-{self.token}",
            )
        insufficient.refresh_from_db()
        self.assertEqual(insufficient.status, "draft")
        self.assertFalse(StockMovement.objects.filter(
            reference_no=insufficient.invoice_no,
        ).exists())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM invoice_party_ledger WHERE sales_invoice_id = %s",
                [insufficient.pk],
            )
            self.assertEqual(cursor.fetchone()[0], 0)

        insufficient.total_amount = Decimal("42.00")
        insufficient.save(update_fields=["total_amount"])
        insufficient_line.quantity = Decimal("6.000")
        insufficient_line.save(update_fields=["quantity"])
        post_invoice(
            invoice_type="sales", invoice_id=insufficient.pk,
            idempotency_key=f"sales-low-{self.token}",
        )
        post_invoice(
            invoice_type="sales", invoice_id=insufficient.pk,
            idempotency_key=f"sales-low-{self.token}",
        )
        insufficient.refresh_from_db()
        self.assertEqual(insufficient.status, "posted")
        self.assertEqual(StockMovement.objects.filter(reference_no=insufficient.invoice_no).count(), 1)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT debit, credit FROM invoice_party_ledger WHERE sales_invoice_id = %s",
                [insufficient.pk],
            )
            self.assertEqual(cursor.fetchall(), [(Decimal("42.00"), Decimal("0.00"))])

    def test_admin_external_reference_correction_targets_only_matching_date(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnDetailAPIView
        header = ReturnHeader.objects.create(return_no=f"REF-{self.token}", return_type="sales",
            customer=self.customer, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 3, 1), original_invoice_date=date(2026, 1, 1),
            external_invoice_no="EXT-SAME", no_invoice_reason="خارجي")
        first = ReturnLine.objects.create(return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, original_unit_cost=7.5, original_invoice_date=date(2026, 1, 1), external_invoice_no="EXT-SAME")
        second = ReturnLine.objects.create(return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, original_unit_cost=7.5, original_invoice_date=date(2026, 2, 1), external_invoice_no="EXT-SAME")
        factory = APIRequestFactory()
        payload = {"action": "admin_correct_external_reference", "old_external_invoice_no": "EXT-SAME",
            "original_invoice_date": "2026-02-01", "external_invoice_no": "EXT-NEW", "reason": "تصحيح"}
        ordinary = MagicMock(is_authenticated=True, is_superuser=False)
        ordinary.has_perm.return_value = True
        request = factory.patch("/", payload, format="json")
        force_authenticate(request, user=ordinary)
        self.assertEqual(ReturnDetailAPIView.as_view()(request, return_id=header.pk).status_code, 403)
        admin = MagicMock(is_authenticated=True, is_superuser=True, pk=123)
        request = factory.patch("/", payload, format="json")
        force_authenticate(request, user=admin)
        self.assertEqual(ReturnDetailAPIView.as_view()(request, return_id=header.pk).status_code, 200)
        first.refresh_from_db(); second.refresh_from_db(); header.refresh_from_db()
        self.assertEqual(first.external_invoice_no, "EXT-SAME")
        self.assertEqual(second.external_invoice_no, "EXT-NEW")
        self.assertEqual(header.external_invoice_no, "EXT-SAME")
        audit = AuditLog.objects.get(entity_type="return", entity_id=header.pk, action="admin_external_reference_corrected")
        self.assertEqual(audit.details["line_ids"], [second.pk])
        self.assertEqual(audit.details["original_invoice_date"], "2026-02-01")

    def test_admin_notes_correction_records_old_new_reason_and_rejects_non_admin(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnDetailAPIView
        header = ReturnHeader.objects.create(return_no=f"NOTE-{self.token}", return_type="sales",
            customer=self.customer, original_sales_invoice=self.invoice, branch=self.branch,
            warehouse=self.warehouse, request_date=date(2026, 2, 10), notes="قديم")
        factory = APIRequestFactory()
        payload = {"action": "admin_correct_notes", "notes": "جديد", "reason": "تصحيح"}
        ordinary = MagicMock(is_authenticated=True, is_superuser=False)
        ordinary.has_perm.return_value = True
        request = factory.patch("/", payload, format="json")
        force_authenticate(request, user=ordinary)
        self.assertEqual(ReturnDetailAPIView.as_view()(request, return_id=header.pk).status_code, 403)
        admin = MagicMock(is_authenticated=True, is_superuser=True, pk=123)
        request = factory.patch("/", payload, format="json")
        force_authenticate(request, user=admin)
        response = ReturnDetailAPIView.as_view()(request, return_id=header.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["notes"], "جديد")
        header.refresh_from_db()
        self.assertEqual(header.notes, "جديد")
        audit = AuditLog.objects.get(entity_type="return", entity_id=header.pk, action="admin_notes_corrected")
        self.assertEqual(audit.details, {"actor_id": 123, "reason": "تصحيح", "old_value": "قديم", "new_value": "جديد"})
    def test_non_admin_cannot_reverse_even_with_return_change_permission(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnActionAPIView
        header = ReturnHeader.objects.create(
            return_no=f"AUTH-REV-{self.token}", return_type="sales", customer=self.customer,
            original_sales_invoice=self.invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        user = MagicMock()
        user.is_authenticated = True
        user.is_superuser = False
        user.has_perm.return_value = True
        request = APIRequestFactory().post(f"/api/returns/{header.pk}/reverse/", {"reason": "اختبار"}, format="json")
        force_authenticate(request, user=user)
        response = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="reverse")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AuditLog.objects.filter(entity_type="return", entity_id=header.pk, action="reversed").exists())

    def test_admin_reversal_creates_compensating_stock_and_credit_entries(self):
        from .services.returns import reverse_posted_return
        header = ReturnHeader.objects.create(
            return_no=f"REV-{self.token}", return_type="sales", customer=self.customer,
            original_sales_invoice=self.invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10.0000")
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity=2, original_unit_price=20, original_unit_cost=Decimal("7.5000"),
        )
        inspect_return_line(return_id=header.pk, line_id=line.pk, accepted_quantity=Decimal("2"),
                            rejected_quantity=Decimal("0"), rejection_reason="")
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"test-reverse-post-{self.token}")
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnDetailAPIView
        admin = MagicMock(is_authenticated=True, is_superuser=True, pk=123)
        request = APIRequestFactory().patch("/", {"action": "admin_correct_notes", "notes": "ملاحظة بعد الترحيل", "reason": "تصحيح إداري"}, format="json")
        force_authenticate(request, user=admin)
        self.assertEqual(ReturnDetailAPIView.as_view()(request, return_id=header.pk).status_code, 200)
        header.refresh_from_db()
        self.assertEqual(header.status, "posted")
        self.assertEqual(header.notes, "ملاحظة بعد الترحيل")
        self.assertTrue(AuditLog.objects.filter(entity_id=header.pk, action="admin_notes_corrected").exists())
        original_credit = CustomerBalanceTransaction.objects.get(return_header=header, transaction_type="return_credit")
        result = reverse_posted_return(return_id=header.pk, reason="تصحيح اختبار", actor_id=1)
        self.assertEqual(result.status, "cancelled")
        self.assertEqual(StockMovement.objects.get(return_header=header, movement_type="reversal").direction, -1)
        self.assertEqual(CustomerBalanceTransaction.objects.get(return_header=header, transaction_type="reversal").amount, original_credit.amount)
        self.assertTrue(AuditLog.objects.filter(entity_id=header.pk, action="reversed").exists())
        with self.assertRaises(ValidationError):
            reverse_posted_return(return_id=header.pk, reason="تكرار", actor_id=1)

    def test_piece_codes_increment_to_six_digits(self):
        from .api import _next_piece_code
        first = _next_piece_code(date(2098, 7, 1))
        second = _next_piece_code(date(2098, 7, 1))
        self.assertRegex(first, r"^98-07-\d{6}$")
        self.assertEqual(int(second[-6:]), int(first[-6:]) + 1)

    def test_manual_piece_code_validation(self):
        from .api import _prepare_return_pieces
        pieces = _prepare_return_pieces(
            {"pieces": [{"piece_code": "98-07-000150"}]}, self.item.pk, Decimal("1"), date(2098, 7, 1)
        )
        self.assertEqual(pieces[0]["piece_code"], "98-07-000150")
        with self.assertRaises(ValueError):
            _prepare_return_pieces(
                {"pieces": [{"piece_code": "98-07-150"}]}, self.item.pk, Decimal("1"), date(2098, 7, 1)
            )

    def test_manual_piece_code_rejects_duplicate_within_same_request(self):
        from .api import _prepare_return_pieces
        with self.assertRaisesMessage(ValueError, "كود القطعة مكرر"):
            _prepare_return_pieces(
                {"pieces": [
                    {"piece_code": "98-07-000151"},
                    {"piece_code": "98-07-000151"},
                ]},
                self.item.pk, Decimal("2"), date(2098, 7, 1),
            )

    def test_manual_piece_code_rejects_code_already_saved_globally(self):
        from .api import _prepare_return_pieces
        from .models import ReturnPieceDetail
        header = ReturnHeader.objects.create(
            return_no=f"RET-{self.token}", return_type="sales",
            customer=self.customer, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2098, 7, 1),
            original_invoice_date=date(2098, 6, 1),
            no_invoice_reason="اختبار فاتورة خارجية",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=Decimal("1"),
            original_unit_price=Decimal("20.00"), original_unit_cost=Decimal("7.5000"),
        )
        existing_code = f"98-07-{int(self.token[-6:], 16) % 1000000:06d}"
        ReturnPieceDetail.objects.create(
            return_line=line, piece_code=existing_code,
        )
        with self.assertRaisesMessage(ValueError, "أحد أكواد القطع مستخدم بالفعل"):
            _prepare_return_pieces(
                {"pieces": [{"piece_code": existing_code}]},
                self.item.pk, Decimal("1"), date(2098, 7, 1),
            )

    def test_supplier_source_piece_reservation_and_rejected_release(self):
        from .api import _prepare_return_pieces, _next_piece_code
        from .models import ItemSupplierLink, ReturnPieceDetail
        from .services.returns import available_supplier_source_pieces, inspect_return_pieces
        supplier = Supplier.objects.create(code=f"SRC-{self.token}", name="Source supplier")
        ItemSupplierLink.objects.create(item=self.item, supplier=supplier)
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10.0000")
        source_header = ReturnHeader.objects.create(
            return_no=f"SR-SRC-{self.token}", return_type="sales", customer=self.customer,
            original_sales_invoice=self.invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        source = ReturnLine.objects.create(return_header=source_header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk, requested_quantity=2,
            original_unit_price=20, original_unit_cost=Decimal("7.5000"))
        p1 = ReturnPieceDetail.objects.create(return_line=source, piece_code=_next_piece_code(date(2026,2,1)), supplier=supplier)
        p2 = ReturnPieceDetail.objects.create(return_line=source, piece_code=_next_piece_code(date(2026,2,1)), supplier=supplier)
        inspect_return_pieces(return_id=source_header.pk, line_id=source.pk, pieces=[
            {"id":p1.pk,"inspection_status":"accepted"}, {"id":p2.pk,"inspection_status":"accepted"}])
        calculate_return(return_id=source_header.pk, calculation_date=date(2026,2,10))
        approve_return(return_id=source_header.pk)
        post_return(return_id=source_header.pk, idempotency_key=f"source-post-{self.token}")
        source.refresh_from_db()
        self.assertEqual(list(available_supplier_source_pieces(source, supplier.pk).values_list("pk", flat=True)), [p1.pk, p2.pk])
        prepared = _prepare_return_pieces({"pieces":[{"source_customer_piece_id":p1.pk}]},
            self.item.pk, Decimal("1"), date(2026,2,1), source, supplier.pk)
        self.assertEqual(prepared[0]["source_customer_piece_id"], p1.pk)
        with self.assertRaisesMessage(ValueError, "مكررة"):
            _prepare_return_pieces({"pieces":[{"source_customer_piece_id":p1.pk},{"source_customer_piece_id":p1.pk}]},
                self.item.pk, Decimal("2"), date(2026,2,1), source, supplier.pk)
        purchase = ReturnHeader.objects.create(return_no=f"PR-SRC-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse, request_date=date(2026,2,10),
            original_invoice_date=date(2026,2,1), no_invoice_reason="Customer return source")
        line = ReturnLine.objects.create(return_header=purchase, item=self.item, source_customer_return_line=source,
            requested_quantity=1, original_unit_price=20)
        reserved = ReturnPieceDetail.objects.create(return_line=line, piece_code=_next_piece_code(date(2026,2,1)),
            supplier=supplier, source_customer_piece=p1)
        self.assertEqual(list(available_supplier_source_pieces(source, supplier.pk).values_list("pk", flat=True)), [p2.pk])
        inspect_return_pieces(return_id=purchase.pk, line_id=line.pk, pieces=[
            {"id":reserved.pk,"inspection_status":"rejected","rejection_reason":"Rejected"}])
        self.assertEqual(list(available_supplier_source_pieces(source, supplier.pk).values_list("pk", flat=True)), [p1.pk, p2.pk])

    def test_incomplete_legacy_supplier_reservation_blocks_source_allocation(self):
        from .services.returns import available_supplier_source_pieces
        from .models import ItemSupplierLink, ReturnPieceDetail
        supplier = Supplier.objects.create(code=f"LEG-{self.token}", name="Legacy supplier")
        ItemSupplierLink.objects.create(item=self.item, supplier=supplier)
        source_header = ReturnHeader.objects.create(
            return_no=f"LEG-SRC-{self.token}", return_type="sales", customer=self.customer,
            original_sales_invoice=self.invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        source = ReturnLine.objects.create(
            return_header=source_header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity=1, original_unit_price=20, original_unit_cost=Decimal("7.5000"),
        )
        piece = ReturnPieceDetail.objects.create(return_line=source, piece_code=f"98-07-{self.token[-6:]}",
                                                 supplier=supplier, inspection_status="accepted")
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10.0000")
        from .services.returns import inspect_return_pieces
        inspect_return_pieces(return_id=source_header.pk, line_id=source.pk, pieces=[
            {"id": piece.pk, "inspection_status": "accepted"}])
        calculate_return(return_id=source_header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=source_header.pk)
        post_return(return_id=source_header.pk, idempotency_key=f"legacy-source-{self.token}")
        source.refresh_from_db()
        purchase = ReturnHeader.objects.create(
            return_no=f"LEG-PR-{self.token}", return_type="purchase", supplier=supplier,
            branch=self.branch, warehouse=self.warehouse, request_date=date(2026, 2, 10),
            original_invoice_date=date(2026, 2, 1), no_invoice_reason="Legacy source",
        )
        legacy = ReturnLine.objects.create(return_header=purchase, item=self.item,
            source_customer_return_line=source, requested_quantity=1, original_unit_price=20)
        self.assertFalse(available_supplier_source_pieces(source, supplier.pk).exists())
        self.assertEqual(list(available_supplier_source_pieces(source, supplier.pk, exclude_line_id=legacy.pk).values_list("pk", flat=True)), [piece.pk])

    def test_creating_item_saves_companies_and_builds_warranty_policy(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import MasterDataAPIView
        from .models import ItemSupplierLink

        supplier = Supplier.objects.create(code=f"COMP-{self.token}", name="Linked company")
        user = get_user_model().objects.create_superuser(
            username="item-create-" + self.token, email="", password="test-password"
        )
        request = APIRequestFactory().post(
            "/api/master-data/items/",
            {
                "name": "New warranty item " + self.token,
                "unit_id": self.item.unit_id,
                "warranty_months": 6,
                "supplier_ids": [supplier.pk],
            },
            format="json",
        )
        force_authenticate(request, user=user)
        response = MasterDataAPIView.as_view()(request, kind="items")

        self.assertEqual(response.status_code, 201, response.data)
        created = Item.objects.get(pk=response.data["id"])
        self.assertEqual(
            list(ItemSupplierLink.objects.filter(item=created, is_active=True).values_list("supplier_id", flat=True)),
            [supplier.pk],
        )
        self.assertEqual(response.data["supplier_ids"], [supplier.pk])
        self.assertNotIn("consumption_date_basis", response.data)
        rule = ItemConsumptionRule.objects.get(item=created, is_active=True)
        self.assertEqual(
            list(rule.tiers.order_by("month_number").values_list("month_number", flat=True)),
            [1, 2, 3, 4, 5, 6],
        )

    def test_editing_item_warranty_creates_consumption_policy(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import MasterDataAPIView

        user = get_user_model().objects.create_superuser(
            username="warranty-" + self.token, email="", password="test-password"
        )
        request = APIRequestFactory().patch(
            f"/api/master-data/items/{self.item.pk}/",
            {"warranty_months": 6},
            format="json",
        )
        force_authenticate(request, user=user)
        response = MasterDataAPIView.as_view()(request, kind="items", object_id=self.item.pk)

        self.assertEqual(response.status_code, 200, response.data)
        rule = ItemConsumptionRule.objects.get(item=self.item, is_active=True)
        self.assertEqual(
            list(rule.tiers.order_by("month_number").values_list("month_number", flat=True)),
            [1, 2, 3, 4, 5, 6],
        )
        first_tier = rule.tiers.get(month_number=1)
        first_tier.value = Decimal("12.5000")
        first_tier.save(update_fields=["value"])
        update = APIRequestFactory().patch(
            f"/api/master-data/items/{self.item.pk}/",
            {"warranty_months": 8}, format="json",
        )
        force_authenticate(update, user=user)
        updated = MasterDataAPIView.as_view()(update, kind="items", object_id=self.item.pk)
        self.assertEqual(updated.status_code, 200, updated.data)
        rule.refresh_from_db()
        self.assertEqual(ItemConsumptionRule.objects.filter(item=self.item, is_active=True).count(), 1)
        self.assertEqual(
            list(rule.tiers.order_by("month_number").values_list("month_number", flat=True)),
            list(range(1, 9)),
        )
        self.assertEqual(rule.tiers.get(month_number=1).value, Decimal("12.5000"))

    def test_item_master_data_saves_optional_category_and_company_links(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import MasterDataAPIView
        from .models import ItemSupplierLink

        supplier = Supplier.objects.create(code=f"SUP-{self.token}", name="Linked Company")
        user = get_user_model().objects.create_superuser(
            username="item-company-" + self.token, email="", password="test-password"
        )
        factory = APIRequestFactory()
        create = factory.post(
            "/api/master-data/items/",
            {
                "name": "Optional Category Item",
                "unit_id": self.item.unit_id,
                "category_id": "",
                "warranty_months": 6,
                "supplier_ids": [supplier.pk],
            },
            format="json",
        )
        force_authenticate(create, user=user)
        response = MasterDataAPIView.as_view()(create, kind="items")
        self.assertEqual(response.status_code, 201, response.data)
        item = Item.objects.get(pk=response.data["id"])
        self.assertIsNone(item.category_id)
        self.assertEqual(list(item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True)), [supplier.pk])
        rule = ItemConsumptionRule.objects.get(item=item, is_active=True)
        self.assertEqual(list(rule.tiers.order_by("month_number").values_list("month_number", flat=True)), [1, 2, 3, 4, 5, 6])

        update = factory.patch(
            f"/api/master-data/items/{item.pk}/", {"supplier_ids": []}, format="json"
        )
        force_authenticate(update, user=user)
        updated = MasterDataAPIView.as_view()(update, kind="items", object_id=item.pk)
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(ItemSupplierLink.objects.filter(item=item, is_active=True).count(), 0)
        self.assertEqual(ItemSupplierLink.objects.filter(item=item, supplier=supplier, is_active=False).count(), 1)

    def test_item_model_is_optional_persistent_and_searchable(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import MasterDataAPIView

        self.assertEqual(self.item.model, "")
        self.item.model = "MODEL-X-" + self.token
        self.item.save(update_fields=["model"])
        self.item.refresh_from_db()
        self.assertEqual(self.item.model, "MODEL-X-" + self.token)

        from django.contrib.auth.models import Group, Permission
        user = get_user_model().objects.create_user(username="model-" + self.token)
        role = Group.objects.create(name="model-viewer-" + self.token)
        role.permissions.add(Permission.objects.get(content_type__app_label="core", codename="view_item"))
        user.groups.add(role)
        request = APIRequestFactory().get("/api/master-data/items/", {"search": self.item.model})
        force_authenticate(request, user=user)
        response = MasterDataAPIView.as_view()(request, kind="items")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any(row["id"] == self.item.pk and row["model"] == self.item.model for row in response.data))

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
                    original_unit_price="20.00", original_unit_cost="7.5000",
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
            original_unit_cost="7.5000",
                )

 
class ReturnServiceIntegrationTests(PostgreSQLSchemaSmokeTests):

    def _posted_customer_source(self, supplier, quantity):
        from .api import _next_piece_code
        from .models import ItemSupplierLink, ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        ItemSupplierLink.objects.create(item=self.item, supplier=supplier)
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10.0000")
        header = ReturnHeader.objects.create(
            return_no=f"SR-SUP-{self.token}", return_type="sales", customer=self.customer,
            original_sales_invoice=self.invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity=quantity, original_unit_price=20, original_unit_cost=Decimal("7.5000"),
        )
        pieces = [ReturnPieceDetail.objects.create(return_line=line, supplier=supplier,
                  piece_code=_next_piece_code(date(2026,2,1))) for _ in range(quantity)]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id":p.pk,"inspection_status":"accepted"} for p in pieces])
        calculate_return(return_id=header.pk, calculation_date=date(2026,2,10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"sup-source-{self.token}")
        return line, pieces

    def test_incremental_piece_inspection_blocks_calculation_until_complete(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk, requested_quantity=2,
            original_unit_price=20, original_unit_cost=Decimal("7.5000"))
        pieces = [ReturnPieceDetail.objects.create(return_line=line,
            piece_code=_next_piece_code(date(2026,2,1))) for _ in range(2)]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id":pieces[0].pk,"inspection_status":"accepted"}])
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, 1)
        self.assertEqual(line.rejected_quantity, 0)
        with self.assertRaises(ValidationError):
            calculate_return(return_id=header.pk, calculation_date=date(2026,2,10))
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id":pieces[1].pk,"inspection_status":"rejected","rejection_reason":"تالف"}])
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, 1)
        self.assertEqual(line.rejected_quantity, 1)

    def test_partial_inspection_consumption_snapshot_and_idempotent_posting(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="3.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="2.000", rejected_quantity="1.000",
            rejection_reason="تالف",
        )
        results = calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        self.assertEqual(results[0].accepted_gross, Decimal("40.00"))
        self.assertEqual(results[0].consumption_amount, Decimal("4.00"))
        self.assertEqual(results[0].customer_due, Decimal("36.00"))
        self.assertEqual(results[0].applied_tier, 1)

        # Once calculation is completed, neither inspected quantities nor
        # the saved calculation snapshot may be edited directly in PostgreSQL.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnLine.objects.filter(pk=line.pk).update(accepted_quantity="1.000")
        calculation_before_approval = ReturnCalculation.objects.get(return_line=line)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnCalculation.objects.filter(pk=calculation_before_approval.pk).update(customer_due="35.00")

        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"post-{self.token}")
        post_return(return_id=header.pk, idempotency_key=f"post-{self.token}")

        header.refresh_from_db()
        self.assertEqual(header.status, "posted")
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=header, transaction_type="return_credit"
            ).count(), 1,
        )
        movement = StockMovement.objects.get(return_header=header)
        self.assertEqual(movement.quantity, Decimal("2.000"))
        self.assertEqual(movement.direction, 1)
        self.assertEqual(movement.unit_cost, Decimal("7.5000"))

        # Calculation snapshots and posted ledgers are append-only.
        calculation = ReturnCalculation.objects.get(return_line=line)
        balance_entry = CustomerBalanceTransaction.objects.get(
            return_header=header, transaction_type="return_credit"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnCalculation.objects.filter(pk=calculation.pk).update(customer_due="35.00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerBalanceTransaction.objects.filter(pk=balance_entry.pk).update(amount="35.00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StockMovement.objects.filter(pk=movement.pk).update(unit_cost="0.0000")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AuditLog.objects.filter(entity_type="return", entity_id=header.pk, action="posted").update(action="edited")

        # Direct database writes must not mutate accepted/rejected quantities or
        # delete a line after the return has been approved and posted.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnLine.objects.filter(pk=line.pk).update(accepted_quantity="1.000")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReturnLine.objects.filter(pk=line.pk).delete()

        # Rejected units were not returned to stock and remain returnable.
        second_header = self.create_return(
            return_no=f"SR-SECOND-{self.token}", warehouse=self.warehouse
        )
        second_line = ReturnLine.objects.create(
            return_header=second_header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="3.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        second_line.refresh_from_db()
        self.assertEqual(second_line.requested_quantity, Decimal("3.000"))

    def test_multi_invoice_calculation_uses_each_line_invoice_date(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        for month, rate in [(1, "10.0000"), (2, "20.0000")]:
            ItemConsumptionTier.objects.create(
                rule=rule, month_number=month, value_type="percent", value=rate,
            )
        second_invoice = SalesInvoice.objects.create(
            invoice_no=f"SI-SECOND-{self.token}", customer=self.customer,
            branch=self.branch, invoice_date=date(2026, 2, 10),
            status="posted", total_amount="100.00",
        )
        second_source = SalesInvoiceLine.objects.create(
            invoice=second_invoice, item=self.item, quantity="5.000",
            unit_price="20.00", original_unit_cost="7.5000",
        )
        header = self.create_return(warehouse=self.warehouse)
        for source in (self.invoice_line, second_source):
            line = ReturnLine.objects.create(
                return_header=header, item=self.item,
                original_invoice_line_id=source.pk, requested_quantity="1.000",
                original_unit_price="20.00", original_unit_cost="7.5000",
            )
            inspect_return_line(
                return_id=header.pk, line_id=line.pk,
                accepted_quantity="1.000", rejected_quantity="0.000",
            )
        results = calculate_return(return_id=header.pk, calculation_date=date(2026, 3, 10))
        self.assertEqual([x.invoice_date_snapshot for x in results],
                         [date(2026, 1, 10), date(2026, 2, 10)])
        self.assertEqual([x.consumption_amount for x in results],
                         [Decimal("4.00"), Decimal("2.00")])

    def test_sales_return_without_effective_consumption_policy_cannot_calculate(self):
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        with self.assertRaisesMessage(ValidationError, "لا توجد سياسة استهلاك سارية"):
            calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        header.refresh_from_db()
        self.assertEqual(header.status, "inspecting")
        self.assertFalse(ReturnCalculation.objects.filter(return_line=line).exists())

    def test_sales_return_with_missing_historical_cost_cannot_post(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        self.invoice_line.original_unit_cost = None
        self.invoice_line.save(update_fields=["original_unit_cost"])
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost=None,
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        with self.assertRaisesMessage(ValidationError, "تكلفة المخزون التاريخية"):
            post_return(return_id=header.pk, idempotency_key=f"missing-cost-{self.token}")
        header.refresh_from_db()
        self.assertEqual(header.status, "approved")
        self.assertFalse(StockMovement.objects.filter(return_header=header).exists())

    def test_customer_credit_can_be_used_and_refunded_partially(self):
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment",
            amount="100.00", direction=1, reference_no="OPEN",
            idempotency_key=f"seed-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 100.00, TRUE)
                RETURNING id
                """,
                [f"SVC-CA-{self.token}", "Customer Service Cashbox"],
            )
            account_id = cursor.fetchone()[0]
        use_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("30.00"),
            document_reference="INV-NEW", idempotency_key=f"use-{self.token}",
        )
        refund_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("20.00"),
            refund_no=f"RF-{self.token}", payment_method="cash",
            financial_account_id=account_id, idempotency_key=f"refund-{self.token}",
        )
        self.assertEqual(customer_available_credit(customer_id=self.customer.pk), Decimal("50.00"))
        usage = CustomerCreditUsage.objects.get(document_reference="INV-NEW")
        refund = CustomerRefund.objects.get(refund_no=f"RF-{self.token}")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerCreditUsage.objects.filter(pk=usage.pk).update(amount="31.00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CustomerRefund.objects.filter(pk=refund.pk).update(amount="21.00")

    def test_customer_credit_idempotency_rejects_changed_payload(self):
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment",
            amount="100.00", direction=1, reference_no="IDEMP-OPEN",
            idempotency_key=f"idem-seed-{self.token}",
        )
        key = f"idem-customer-use-{self.token}"
        first = use_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("25.00"),
            document_reference="INV-IDEM-1", idempotency_key=key,
        )
        retry = use_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("25.00"),
            document_reference="INV-IDEM-1", idempotency_key=key,
        )
        self.assertEqual(first.pk, retry.pk)
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            use_customer_credit(
                customer_id=self.customer.pk, amount=Decimal("20.00"),
                document_reference="INV-IDEM-1", idempotency_key=key,
            )
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            use_customer_credit(
                customer_id=self.customer.pk, amount=Decimal("25.00"),
                document_reference="INV-IDEM-2", idempotency_key=key,
            )

    def test_customer_refund_idempotency_rejects_changed_payload(self):
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment",
            amount="100.00", direction=1, reference_no="REFUND-IDEM-OPEN",
            idempotency_key=f"idem-refund-seed-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 100.00, TRUE)
                RETURNING id
                """,
                [f"IDEM-CA-{self.token}", "Customer Idempotency Cashbox"],
            )
            account_id = cursor.fetchone()[0]
        key = f"idem-customer-refund-{self.token}"
        first = refund_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("15.00"),
            refund_no=f"RF-IDEM-{self.token}", payment_method="cash",
            financial_account_id=account_id, idempotency_key=key,
        )
        retry = refund_customer_credit(
            customer_id=self.customer.pk, amount=Decimal("15.00"),
            refund_no=f"RF-IDEM-{self.token}", payment_method="cash",
            financial_account_id=account_id, idempotency_key=key,
        )
        self.assertEqual(first.pk, retry.pk)
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            refund_customer_credit(
                customer_id=self.customer.pk, amount=Decimal("16.00"),
                refund_no=f"RF-IDEM-{self.token}", payment_method="cash",
                financial_account_id=account_id, idempotency_key=key,
            )
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            refund_customer_credit(
                customer_id=self.customer.pk, amount=Decimal("15.00"),
                refund_no=f"RF-IDEM-{self.token}", payment_method="bank",
                financial_account_id=account_id, idempotency_key=key,
            )

    def test_all_twelve_consumption_tiers_apply_by_elapsed_month(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        for month in range(1, 13):
            ItemConsumptionTier.objects.create(
                rule=rule, month_number=month,
                value_type="percent" if month % 2 else "fixed",
                value=str(month) if month % 2 else "0.5000",
            )

        for month in range(1, 13):
            month_index = 1 + month
            calculation_date = date(
                2026 + (month_index - 1) // 12,
                (month_index - 1) % 12 + 1,
                10,
            )
            header = self.create_return(
                return_no=f"SR-TIER-{month}-{self.token}", warehouse=self.warehouse,
            )
            line = ReturnLine.objects.create(
                return_header=header, item=self.item,
                original_invoice_line_id=self.invoice_line.pk,
                requested_quantity="0.100", original_unit_price="20.00",
                original_unit_cost="7.5000",
            )
            inspect_return_line(
                return_id=header.pk, line_id=line.pk,
                accepted_quantity="0.100", rejected_quantity="0.000",
            )
            result = calculate_return(
                return_id=header.pk, calculation_date=calculation_date,
            )[0]
            self.assertEqual(result.elapsed_months, month)
            self.assertEqual(result.applied_tier, month)
            self.assertEqual(result.consumption_type, "percent" if month % 2 else "fixed")
            expected = (
                Decimal("2.00") * Decimal(month) / Decimal("100")
                if month % 2 else Decimal("0.100") * Decimal("0.5000")
            ).quantize(Decimal("0.01"))
            self.assertEqual(result.consumption_amount, expected)

    def test_missing_monthly_tier_blocks_customer_return_calculation(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        with self.assertRaisesMessage(ValidationError, "لا توجد شريحة استهلاك للشهر رقم 2"):
            calculate_return(return_id=header.pk, calculation_date=date(2026, 3, 10))
        header.refresh_from_db()
        self.assertEqual(header.status, "inspecting")
        self.assertFalse(ReturnCalculation.objects.filter(return_line=line).exists())

    def test_manual_consumption_after_twelve_months_requires_reason(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        result = calculate_return(
            return_id=header.pk, calculation_date=date(2027, 2, 10),
            manual_inputs={line.pk: {"amount": "5.00", "reason": "فحص يدوي"}},
        )[0]
        self.assertEqual(result.elapsed_months, 13)
        self.assertEqual(result.consumption_type, "manual")
        self.assertEqual(result.consumption_amount, Decimal("5.00"))
        self.assertEqual(result.customer_due, Decimal("15.00"))

    def test_manual_piece_consumption_rejects_invalid_amount_and_rolls_back(self):
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces

        ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        pieces = [
            ReturnPieceDetail.objects.create(
                return_line=line, piece_code=f"25-01-{int(self.token[:6], 16) % 800000 + 100000 + n:06d}",
                production_date=date(2025, 1, 10),
            ) for n in (0, 1)
        ]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=[
            {"id": p.pk, "inspection_status": "accepted", "rejection_reason": ""}
            for p in pieces
        ])
        for amount, reason in (("20.01", "فحص"), ("-0.01", "فحص"), ("5.00", "")):
            inputs = {
                f"piece:{pieces[0].pk}": {"amount": "5.00", "reason": "فحص"},
                f"piece:{pieces[1].pk}": {"amount": amount, "reason": reason},
            }
            with self.subTest(amount=amount, reason=reason):
                with self.assertRaises(ValidationError):
                    calculate_return(return_id=header.pk, calculation_date=date(2027, 2, 10), manual_inputs=inputs)
                self.assertFalse(ReturnCalculation.objects.filter(return_line=line).exists())
                for piece in pieces:
                    piece.refresh_from_db()
                    self.assertIsNone(piece.consumption_amount)

        inputs = {
            f"piece:{pieces[0].pk}": {"amount": "0.00", "reason": "فحص"},
            f"piece:{pieces[1].pk}": {"amount": "20.00", "reason": "فحص"},
        }
        result = calculate_return(
            return_id=header.pk, calculation_date=date(2027, 2, 10), manual_inputs=inputs,
        )[0]
        self.assertEqual(result.consumption_amount, Decimal("20.00"))
        self.assertEqual(result.customer_due, Decimal("20.00"))
        for piece, expected in zip(pieces, (Decimal("0.00"), Decimal("20.00"))):
            piece.refresh_from_db()
            self.assertEqual(piece.consumption_amount, expected)
            self.assertEqual(piece.consumption_type, "manual")

    def test_supplier_credit_idempotency_rejects_changed_payload(self):
        supplier = Supplier.objects.create(code=f"IDEM-S-{self.token}", name="Idempotency Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="80.00",
            direction=1, reference_no="IDEM-S-OPEN", idempotency_key=f"idem-s-seed-{self.token}",
        )
        use_key = f"idem-s-use-{self.token}"
        first_use = use_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("20.00"),
            document_reference="PUR-SET-1", idempotency_key=use_key,
        )
        retry_use = use_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("20.00"),
            document_reference="PUR-SET-1", idempotency_key=use_key,
        )
        self.assertEqual(first_use.pk, retry_use.pk)
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            use_supplier_credit(
                supplier_id=supplier.pk, amount=Decimal("19.00"),
                document_reference="PUR-SET-1", idempotency_key=use_key,
            )

        refund_key = f"idem-s-refund-{self.token}"
        first_refund = refund_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("10.00"),
            refund_no=f"SUP-IDEM-RF-{self.token}", payment_method="cash",
            idempotency_key=refund_key,
        )
        retry_refund = refund_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("10.00"),
            refund_no=f"SUP-IDEM-RF-{self.token}", payment_method="cash",
            idempotency_key=refund_key,
        )
        self.assertEqual(first_refund.pk, retry_refund.pk)
        with self.assertRaisesMessage(ValidationError, "بطلب مختلف"):
            refund_supplier_credit(
                supplier_id=supplier.pk, amount=Decimal("9.00"),
                refund_no=f"SUP-IDEM-RF-{self.token}", payment_method="cash",
                idempotency_key=refund_key,
            )

    def test_supplier_credit_can_be_settled_with_replacement_goods_and_cash(self):
        supplier = Supplier.objects.create(code=f"COMBO-S-{self.token}", name="Combined Settlement Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no=f"COMBO-OPEN-{self.token}",
            idempotency_key=f"combo-open-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance) VALUES (%s, %s, 'cash', 'EGP', 0) RETURNING id",
                [f"COMBO-FA-{self.token}", "Combined Settlement Cash"],
            )
            cash_account_id = cursor.fetchone()[0]
        payload = {
            "supplier_id": supplier.pk,
            "financial_account_id": cash_account_id,
            "cash_amount": Decimal("20.00"),
            "payment_method": "cash",
            "document_reference": f"COMBO-{self.token}",
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "2.000", "unit_cost": "15.0000",
            }],
            "idempotency_key": f"combo-settle-{self.token}",
        }
        first = receive_supplier_credit_settlement(**payload)
        retry = receive_supplier_credit_settlement(**payload)
        self.assertEqual(first, retry)
        self.assertEqual(AuditLog.objects.filter(entity_type="supplier", entity_id=supplier.pk,
            action="credit_settlement_received", details__idempotency_key=payload["idempotency_key"]).count(), 1)
        with self.assertRaisesMessage(ValidationError, "بيانات تسوية مختلفة"):
            receive_supplier_credit_settlement(**{**payload, "document_reference": f"OTHER-{self.token}"})
        other_item = Item.objects.create(code=f"COMBO-OTHER-{self.token}", name="Other barter item", unit=self.item.unit)
        with self.assertRaisesMessage(ValidationError, "بيانات تسوية مختلفة"):
            receive_supplier_credit_settlement(**{**payload, "goods_lines": [{**payload["goods_lines"][0], "item_id": other_item.pk}]})
        self.assertFalse(StockMovement.objects.filter(item=other_item).exists())
        self.assertEqual(Decimal(first["goods_amount"]), Decimal("30.00"))
        self.assertEqual(Decimal(first["cash_amount"]), Decimal("20.00"))
        self.assertEqual(Decimal(first["remaining_credit"]), Decimal("50.00"))
        movement = StockMovement.objects.get(
            idempotency_key=f"combo-settle-{self.token}:stock:1"
        )
        self.assertEqual(movement.movement_type, "purchase_receipt")
        self.assertEqual(movement.direction, 1)
        self.assertEqual(movement.quantity, Decimal("2.000"))
        self.assertEqual(movement.unit_cost, Decimal("15.0000"))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT account_id, transaction_type, direction, amount FROM financial_account_transactions WHERE idempotency_key = %s",
                [f"supplier-credit-cash:{payload['idempotency_key']}"],
            )
            cash_movement = cursor.fetchone()
        self.assertEqual(cash_movement, (cash_account_id, "adjustment", 1, Decimal("20.00")))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id = %s", [cash_account_id])
            self.assertEqual(cursor.fetchone()[0], Decimal("20.00"))
        with self.assertRaises(ValidationError):
            receive_supplier_credit_settlement(
                **{**payload, "cash_amount": Decimal("21.00")}
            )

        with self.assertRaises(ValidationError):
            receive_supplier_credit_settlement(
                **{**payload, "goods_lines": [{**payload["goods_lines"][0], "quantity": "3.000"}]}
            )
        with self.assertRaises(ValidationError):
            receive_supplier_credit_settlement(
                **{**payload, "document_reference": f"COMBO-CHANGED-{self.token}"}
            )

    def test_supplier_barter_multiple_warehouses_rolls_back_invalid_settlement(self):
        supplier = Supplier.objects.create(code=f"MULTI-{self.token}", name="Multi warehouse supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no=f"MULTI-OPEN-{self.token}",
            idempotency_key=f"multi-open-{self.token}",
        )
        goods = [
            {"item_id": self.item.pk, "warehouse_id": self.other_warehouse.pk,
             "quantity": "1", "unit_cost": "10"},
            {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
             "quantity": "2", "unit_cost": "15"},
        ]
        payload = dict(supplier_id=supplier.pk, cash_amount=Decimal("0"),
                       payment_method="", financial_account_id=None,
                       document_reference=f"MULTI-{self.token}",
                       idempotency_key=f"multi-settle-{self.token}")
        with self.assertRaises(ValidationError):
            receive_supplier_credit_settlement(**payload, goods_lines=goods + [
                {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                 "quantity": "1", "unit_cost": "1"},
            ])
        self.assertFalse(StockMovement.objects.filter(
            idempotency_key__startswith=f"{payload['idempotency_key']}:stock:").exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(
            idempotency_key=f"{payload['idempotency_key']}:goods").exists())
        with self.assertRaisesMessage(ValidationError, "أكبر من رصيد المورد"):
            receive_supplier_credit_settlement(**payload, goods_lines=[
                goods[0], {**goods[1], "quantity": "7"},
            ])
        self.assertFalse(StockMovement.objects.filter(
            idempotency_key__startswith=f"{payload['idempotency_key']}:stock:").exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(
            idempotency_key=f"{payload['idempotency_key']}:goods").exists())
        result = receive_supplier_credit_settlement(**payload, goods_lines=goods)
        self.assertEqual(result, receive_supplier_credit_settlement(**payload, goods_lines=goods))
        self.assertEqual(Decimal(result["goods_amount"]), Decimal("40.00"))
        self.assertEqual(Decimal(result["remaining_credit"]), Decimal("60.00"))
        self.assertEqual(SupplierBalanceTransaction.objects.filter(idempotency_key=f"{payload['idempotency_key']}:goods").count(), 1)
        for index, line in enumerate(goods, 1):
            movement = StockMovement.objects.get(idempotency_key=f"{payload['idempotency_key']}:stock:{index}")
            self.assertEqual(movement.warehouse_id, line["warehouse_id"])
            self.assertEqual(movement.quantity, Decimal(line["quantity"]))
        self.assertEqual(StockMovement.objects.filter(
            idempotency_key__startswith=f"{payload['idempotency_key']}:stock:").count(), 2)

    def test_supplier_barter_rejects_invalid_cash_without_side_effects(self):
        supplier = Supplier.objects.create(code=f"BAD-CASH-{self.token}", name="Invalid cash supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no=f"BAD-CASH-OPEN-{self.token}",
            idempotency_key=f"bad-cash-open-{self.token}",
        )
        payload = dict(supplier_id=supplier.pk, payment_method="cash",
                       financial_account_id=None, document_reference=f"BAD-CASH-{self.token}",
                       idempotency_key=f"bad-cash-{self.token}",
                       goods_lines=[{"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                                     "quantity": "1", "unit_cost": "10"}])
        for invalid in ("NaN", "Infinity", "-Infinity", "invalid", None):
            with self.subTest(cash=invalid):
                with self.assertRaisesMessage(ValidationError, "المبلغ النقدي غير صحيح"):
                    receive_supplier_credit_settlement(**payload, cash_amount=invalid)
        self.assertFalse(StockMovement.objects.filter(
            idempotency_key__startswith=f"{payload['idempotency_key']}:stock:").exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(
            idempotency_key__startswith=f"{payload['idempotency_key']}:").exists())

    def test_supplier_barter_rejects_out_of_range_goods_without_side_effects(self):
        supplier = Supplier.objects.create(code=f"RANGE-{self.token}", name="Range supplier")
        payload = dict(supplier_id=supplier.pk, cash_amount=Decimal("0"),
                       payment_method="", financial_account_id=None,
                       document_reference=f"RANGE-{self.token}",
                       idempotency_key=f"range-{self.token}")
        for field in ("quantity", "unit_cost"):
            goods = {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                     "quantity": "1", "unit_cost": "10"}
            goods[field] = "1e100"
            with self.subTest(field=field):
                with self.assertRaisesMessage(ValidationError, "خارج النطاق المسموح"):
                    receive_supplier_credit_settlement(**payload, goods_lines=[goods])
        self.assertFalse(StockMovement.objects.filter(
            idempotency_key__startswith=payload["idempotency_key"]).exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_rejects_overflowing_goods_total(self):
        supplier = Supplier.objects.create(code=f"TOTAL-{self.token}", name="Total range supplier")
        payload = dict(supplier_id=supplier.pk, cash_amount=Decimal("0"), payment_method="",
                       financial_account_id=None, document_reference=f"TOTAL-{self.token}",
                       idempotency_key=f"total-{self.token}")
        for quantity, unit_cost in (("1e20", "1e20"), ("1e20", "1e6")):
            with self.subTest(quantity=quantity, unit_cost=unit_cost):
                goods = {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                         "quantity": quantity, "unit_cost": unit_cost}
                with self.assertRaisesMessage(ValidationError, "إجمالي تكلفة البضاعة البديلة خارج النطاق"):
                    receive_supplier_credit_settlement(**payload, goods_lines=[goods])
        self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=payload["idempotency_key"]).exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_rejects_goods_rounding_to_zero_value(self):
        supplier = Supplier.objects.create(code=f"ZERO-{self.token}", name="Zero value supplier")
        goods = {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                 "quantity": "0.001", "unit_cost": "0.0001"}
        payload = dict(supplier_id=supplier.pk, cash_amount=Decimal("0"), payment_method="",
                       financial_account_id=None, document_reference=f"ZERO-{self.token}",
                       idempotency_key=f"zero-{self.token}", goods_lines=[goods])
        with self.assertRaisesMessage(ValidationError, "قيمة بند البضاعة البديلة أقل من دقة العملة"):
            receive_supplier_credit_settlement(**payload)
        self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=payload["idempotency_key"]).exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_rejects_negative_and_subcent_cash_with_goods(self):
        supplier = Supplier.objects.create(code=f"SMALL-{self.token}", name="Small cash supplier")
        goods = {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                 "quantity": "1", "unit_cost": "1"}
        for index, amount in enumerate(("-0.001", "0.001")):
            with self.subTest(amount=amount):
                key = f"small-cash-{self.token}-{index}"
                with self.assertRaises(ValidationError):
                    receive_supplier_credit_settlement(
                        supplier_id=supplier.pk, cash_amount=Decimal(amount), payment_method="",
                        financial_account_id=None, document_reference=f"SMALL-{self.token}",
                        idempotency_key=key, goods_lines=[goods])
                self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=key).exists())
                self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_rejects_fractional_identifiers_without_side_effects(self):
        supplier = Supplier.objects.create(code=f"FRACT-{self.token}", name="Fractional identifier supplier")
        for index, (item_id, warehouse_id) in enumerate(((1.5, self.warehouse.pk), (self.item.pk, 1.5), (True, self.warehouse.pk))):
            key = f"fractional-{self.token}-{index}"
            with self.subTest(item_id=item_id, warehouse_id=warehouse_id):
                with self.assertRaises(ValidationError):
                    receive_supplier_credit_settlement(
                        supplier_id=supplier.pk, cash_amount=Decimal("0"), payment_method="",
                        financial_account_id=None, document_reference=f"FRACT-{self.token}",
                        idempotency_key=key,
                        goods_lines=[{"item_id": item_id, "warehouse_id": warehouse_id,
                                      "quantity": "1", "unit_cost": "1"}])
                self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=key).exists())
                self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_rejects_overflowing_item_identifier_without_side_effects(self):
        supplier = Supplier.objects.create(code=f"BAD-ID-{self.token}", name="Invalid item supplier")
        key = f"bad-item-{self.token}"
        with self.assertRaisesMessage(ValidationError, "بيانات الصنف أو المخزن"):
            receive_supplier_credit_settlement(
                supplier_id=supplier.pk, cash_amount=Decimal("0"), payment_method="",
                financial_account_id=None, document_reference=f"BAD-ID-{self.token}",
                idempotency_key=key,
                goods_lines=[{"item_id": float("inf"), "warehouse_id": self.warehouse.pk,
                              "quantity": "1", "unit_cost": "1"}])
        self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=key).exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_sums_credit_beyond_single_transaction_range(self):
        supplier = Supplier.objects.create(code=f"CREDIT-{self.token}", name="Credit range supplier")
        for index in (1, 2):
            SupplierBalanceTransaction.objects.create(
                supplier=supplier, transaction_type="adjustment", amount=Decimal("999999999999.99"),
                direction=1, reference_no=f"CREDIT-{self.token}-{index}",
                idempotency_key=f"credit-open-{self.token}-{index}")
        goods = {"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                 "quantity": "1", "unit_cost": "1"}
        key = f"credit-range-{self.token}"
        result = receive_supplier_credit_settlement(
            supplier_id=supplier.pk, cash_amount=Decimal("0"), payment_method="",
            financial_account_id=None, document_reference=f"CREDIT-{self.token}",
            idempotency_key=key, goods_lines=[goods])
        self.assertEqual(Decimal(result["remaining_credit"]), Decimal("1999999999998.98"))
        self.assertEqual(StockMovement.objects.filter(idempotency_key__startswith=key).count(), 1)

    def test_supplier_barter_rejects_overflowing_combined_total(self):
        supplier = Supplier.objects.create(code=f"COMB-{self.token}", name="Combined range supplier")
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance) VALUES (%s, %s, 'cash', 'EGP', 0) RETURNING id", [f"COMB-FA-{self.token}", "Combined cash"])
            account_id = cursor.fetchone()[0]
        payload = dict(supplier_id=supplier.pk, cash_amount=Decimal("9e25"), payment_method="cash",
                       financial_account_id=account_id, document_reference=f"COMB-{self.token}",
                       idempotency_key=f"comb-{self.token}",
                       goods_lines=[{"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                                     "quantity": "9e19", "unit_cost": "1e6"}])
        with self.assertRaisesMessage(ValidationError, "إجمالي البضاعة والنقد خارج النطاق"):
            receive_supplier_credit_settlement(**payload)
        self.assertFalse(StockMovement.objects.filter(idempotency_key__startswith=payload["idempotency_key"]).exists())
        self.assertFalse(SupplierBalanceTransaction.objects.filter(supplier=supplier).exists())

    def test_supplier_barter_supports_cash_only_and_goods_only_with_exact_retry(self):
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance) VALUES (%s, %s, 'cash', 'EGP', 0) RETURNING id",
                           [f"MODES-FA-{self.token}", "Barter modes cash"])
            account_id = cursor.fetchone()[0]
        for mode in ("cash", "goods"):
            with self.subTest(mode=mode):
                supplier = Supplier.objects.create(code=f"MODE-{mode}-{self.token}", name=f"Supplier {mode}")
                SupplierBalanceTransaction.objects.create(supplier=supplier, transaction_type="adjustment",
                    amount="100.00", direction=1, reference_no=f"OPEN-{mode}-{self.token}",
                    idempotency_key=f"open-{mode}-{self.token}")
                payload = {"supplier_id": supplier.pk, "cash_amount": Decimal("30.00") if mode == "cash" else Decimal("0.00"),
                    "payment_method": "cash" if mode == "cash" else "",
                    "financial_account_id": account_id if mode == "cash" else None,
                    "document_reference": f"MODE-{mode}-{self.token}", "idempotency_key": f"mode-{mode}-{self.token}",
                    "goods_lines": [] if mode == "cash" else [{"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                        "quantity": "2", "unit_cost": "15"}]}
                result = receive_supplier_credit_settlement(**payload)
                self.assertEqual(result, receive_supplier_credit_settlement(**payload))
                self.assertEqual(Decimal(result["remaining_credit"]), Decimal("70.00"))
                self.assertEqual(Decimal(result["cash_amount"]), Decimal("30.00") if mode == "cash" else Decimal("0.00"))
                self.assertEqual(Decimal(result["goods_amount"]), Decimal("30.00") if mode == "goods" else Decimal("0.00"))
                self.assertEqual(StockMovement.objects.filter(idempotency_key=f"mode-{mode}-{self.token}:stock:1").count(), 1 if mode == "goods" else 0)
    def test_supplier_return_requires_source_document(self):
        supplier = Supplier.objects.create(code=f"SRC-REQ-{self.token}", name="Source Required Supplier")
        header = ReturnHeader.objects.create(
            return_no=f"PR-SRC-REQ-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 1, 10),
            no_invoice_reason="إعادة توريد بضاعة مرتجعة من عميل",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity="1.000",
            original_unit_price="20.00",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        with self.assertRaisesMessage(ValidationError, "بضاعة مستلمة من مرتجع عميل مرحّل"):
            post_return(return_id=header.pk, idempotency_key=f"source-required-{self.token}")

    def test_supplier_return_cannot_reuse_customer_return_quantity(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        supplier = Supplier.objects.create(code=f"SS-{self.token}", name="Source supplier")
        source, source_pieces = self._posted_customer_source(supplier, 2)
        def make_return(number, source_piece):
            header = ReturnHeader.objects.create(
                return_no=f"PR-SOURCE-{number}-{self.token}", return_type="purchase",
                supplier=supplier, branch=self.branch, warehouse=self.warehouse,
                request_date=date(2026, 2, 10), original_invoice_date=date(2026,2,1),
                no_invoice_reason="Customer return source",
            )
            line = ReturnLine.objects.create(
                return_header=header, item=self.item, requested_quantity=1,
                original_unit_price=20, source_customer_return_line=source,
            )
            piece = ReturnPieceDetail.objects.create(return_line=line, supplier=supplier,
                piece_code=_next_piece_code(date(2026,2,1)), source_customer_piece=source_piece)
            inspect_return_pieces(return_id=header.pk, line_id=line.pk,
                pieces=[{"id":piece.pk,"inspection_status":"accepted"}])
            calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
            approve_return(return_id=header.pk)
            return header
        first = make_return(1, source_pieces[0])
        post_return(return_id=first.pk, idempotency_key=f"source-first-{self.token}")
        # The database reservation guard rejects a duplicate source piece as soon
        # as it is assigned, before the second supplier return can be posted.
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            make_return(2, source_pieces[0])
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("20.00"))

    def test_posted_supplier_reason_only_correction_preserves_credit(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return

        supplier = Supplier.objects.create(code=f"RSN-{self.token}", name="Reason Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 2)
        header = ReturnHeader.objects.create(
            return_no=f"PR-RSN-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=2,
            original_unit_price=20, source_customer_return_line=source,
        )
        pieces = [ReturnPieceDetail.objects.create(
            return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)),
            source_customer_piece=source_piece,
        ) for source_piece in source_pieces]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=[
            {"id": pieces[0].pk, "inspection_status": "accepted"},
            {"id": pieces[1].pk, "inspection_status": "rejected", "rejection_reason": "سبب قديم"},
        ])
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"reason-post-{self.token}")
        before_credit = supplier_available_credit(supplier_id=supplier.pk)
        before_stock = StockMovement.objects.filter(return_header=header).count()
        before_ledger = SupplierBalanceTransaction.objects.filter(return_header=header).count()
        key = f"reason-only-{self.token}"
        for _ in range(2):
            correct_posted_return(return_id=header.pk, changes={
                line.pk: {"rejection_reason": "سبب مصحح"},
            }, reason="تصحيح سبب الرفض", actor_id=123, request_key=key)
        line.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, "مفتاح التصحيح مستخدم بالفعل لبيانات مختلفة"):
            correct_posted_return(return_id=header.pk, changes={
                line.pk: {"rejection_reason": "سبب مختلف"},
            }, reason="تصحيح سبب الرفض", actor_id=123, request_key=key)
        self.assertEqual(line.rejection_reason, "سبب مصحح")
        self.assertEqual(SupplierBalanceTransaction.objects.filter(return_header=header).count(), before_ledger)
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), before_credit)
        self.assertEqual(StockMovement.objects.filter(return_header=header).count(), before_stock)
        self.assertEqual(AuditLog.objects.filter(entity_type="return", entity_id=header.pk,
            action="price_corrected", details__request_key=key).count(), 1)

    def test_supplier_price_correction_cannot_overdraw_settled_credit(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces, use_supplier_credit
        from .services.return_corrections import correct_posted_return

        supplier = Supplier.objects.create(code=f"OD-{self.token}", name="Overdraft Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 1)
        header = ReturnHeader.objects.create(
            return_no=f"PR-OD-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(return_header=header, item=self.item,
            requested_quantity=1, original_unit_price=20, source_customer_return_line=source)
        piece = ReturnPieceDetail.objects.create(return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)), source_customer_piece=source_pieces[0])
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"od-post-{self.token}")
        credit = supplier_available_credit(supplier_id=supplier.pk)
        self.assertGreater(credit, 0)
        use_supplier_credit(supplier_id=supplier.pk, amount=credit,
            document_reference=f"OD-{self.token}", idempotency_key=f"od-use-{self.token}")
        before = SupplierBalanceTransaction.objects.filter(return_header=header).count()
        with self.assertRaisesMessage(ValidationError, "يتجاوز الرصيد المتاح"):
            correct_posted_return(return_id=header.pk, changes={
                line.pk: {"original_unit_price": 1},
            }, reason="تصحيح بعد التسوية", actor_id=123, request_key=f"od-correct-{self.token}")
        line.refresh_from_db()
        self.assertEqual(line.original_unit_price, Decimal("20"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), 0)
        self.assertEqual(SupplierBalanceTransaction.objects.filter(return_header=header).count(), before)

    def test_posted_supplier_price_correction_increase_and_decrease_reconciles_credit(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces, supplier_available_credit
        from .services.return_corrections import correct_posted_return

        supplier = Supplier.objects.create(code=f"PRICE-{self.token}", name="Price Correction Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 1)
        header = ReturnHeader.objects.create(
            return_no=f"PR-PRICE-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, source_customer_return_line=source,
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)),
            source_customer_piece=source_pieces[0],
        )
        inspect_return_pieces(
            return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}],
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"price-post-{self.token}")

        initial_credit = supplier_available_credit(supplier_id=supplier.pk)
        self.assertEqual(initial_credit, Decimal("20.00"))
        initial_stock_movements = StockMovement.objects.filter(return_header=header).count()
        initial_ledger_count = SupplierBalanceTransaction.objects.filter(return_header=header).count()

        for label, corrected_price, expected_credit, expected_delta, direction in (
            ("increase", "25.00", Decimal("25.00"), Decimal("5.00"), 1),
            ("decrease", "18.00", Decimal("18.00"), Decimal("7.00"), -1),
        ):
            with self.subTest(direction=label):
                key = f"supplier-price-{label}-{self.token}"
                correct_posted_return(
                    return_id=header.pk,
                    changes={line.pk: {"original_unit_price": corrected_price}},
                    reason=f"اختبار تصحيح سعر مرتجع المورد {label}",
                    actor_id=123, request_key=key,
                )
                line.refresh_from_db()
                self.assertEqual(line.original_unit_price, Decimal(corrected_price))
                self.assertEqual(
                    supplier_available_credit(supplier_id=supplier.pk), expected_credit
                )
                self.assertEqual(
                    StockMovement.objects.filter(return_header=header).count(),
                    initial_stock_movements,
                )
                adjustment = SupplierBalanceTransaction.objects.get(
                    return_header=header, idempotency_key=f"correction:{header.pk}:{key}"
                )
                self.assertEqual(adjustment.amount, expected_delta)
                self.assertEqual(adjustment.direction, direction)
                audit = AuditLog.objects.get(
                    entity_type="return", entity_id=header.pk, action="price_corrected",
                    details__request_key=key,
                )
                self.assertEqual(audit.details["reason"], f"اختبار تصحيح سعر مرتجع المورد {label}")
                self.assertEqual(audit.details["lines"][0]["old_price"],
                                 "20.00" if label == "increase" else "25.00")
                self.assertEqual(audit.details["lines"][0]["new_price"], corrected_price)

        self.assertEqual(
            SupplierBalanceTransaction.objects.filter(return_header=header).count(),
            initial_ledger_count + 2,
        )


    def test_posted_supplier_piece_set_add_delete_reconciles_credit(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return_piece_set

        supplier = Supplier.objects.create(code=f"PCS-{self.token}", name="Piece Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 3)
        header = ReturnHeader.objects.create(
            return_no=f"PR-PCS-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, source_customer_return_line=source,
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)),
            source_customer_piece=source_pieces[0],
        )
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"pcs-post-{self.token}")
        correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"add_pieces": [{
                "status": "accepted", "source_customer_piece_id": source_pieces[1].pk,
            }]}},
            reason="إضافة قطعة مورد", actor_id=123, request_key=f"pcs-add-{self.token}",
        )
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, Decimal("2"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("40.00"))
        movement = StockMovement.objects.get(idempotency_key=f"correction:{header.pk}:pcs-add-{self.token}:stock:{line.pk}")
        self.assertEqual(movement.direction, -1)
        self.assertEqual(movement.quantity, Decimal("1.000"))
        self.assertEqual(movement.unit_cost, Decimal("7.5000"))
        added = ReturnPieceDetail.objects.get(return_line=line, source_customer_piece=source_pieces[1])
        correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"delete_piece_ids": [added.pk]}},
            reason="حذف قطعة مورد", actor_id=123, request_key=f"pcs-del-{self.token}",
        )
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, Decimal("1"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("20.00"))
        movement = StockMovement.objects.get(idempotency_key=f"correction:{header.pk}:pcs-del-{self.token}:stock:{line.pk}")
        self.assertEqual(movement.direction, 1)
        self.assertEqual(movement.quantity, Decimal("1.000"))
        self.assertEqual(movement.unit_cost, Decimal("7.5000"))
        self.assertTrue(ReturnPieceDetail.objects.filter(pk=source_pieces[1].pk).exists())
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 1)

        correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"add_pieces": [{
                "status": "rejected", "reason": "تالف", "source_customer_piece_id": source_pieces[2].pk,
            }]}},
            reason="إضافة قطعة مرفوضة", actor_id=123, request_key=f"pcs-rej-add-{self.token}",
        )
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, Decimal("1"))
        self.assertEqual(line.rejected_quantity, Decimal("1"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("20.00"))
        self.assertFalse(StockMovement.objects.filter(idempotency_key=f"correction:{header.pk}:pcs-rej-add-{self.token}:stock:{line.pk}").exists())
        rejected = ReturnPieceDetail.objects.get(return_line=line, source_customer_piece=source_pieces[2])
        correct_posted_return_piece_set(
            return_id=header.pk, changes={str(line.pk): {"delete_piece_ids": [rejected.pk]}},
            reason="حذف قطعة مرفوضة", actor_id=123, request_key=f"pcs-rej-del-{self.token}",
        )
        line.refresh_from_db()
        self.assertEqual(line.rejected_quantity, Decimal("0"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("20.00"))
        self.assertFalse(StockMovement.objects.filter(idempotency_key=f"correction:{header.pk}:pcs-rej-del-{self.token}:stock:{line.pk}").exists())

    def test_supplier_piece_correction_rolls_back_after_stock_write_failure(self):
        from unittest.mock import patch
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return_piece_set

        supplier = Supplier.objects.create(code=f"RB-{self.token}", name="Rollback Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 2)
        header = ReturnHeader.objects.create(
            return_no=f"PR-RB-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, source_customer_return_line=source,
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)),
            source_customer_piece=source_pieces[0],
        )
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"rb-post-{self.token}")
        line.refresh_from_db()
        before = (
            line.requested_quantity, line.accepted_quantity, line.rejected_quantity,
            ReturnCalculation.objects.get(return_line=line).customer_due,
            supplier_available_credit(supplier_id=supplier.pk),
            StockMovement.objects.filter(return_header=header).count(),
            SupplierBalanceTransaction.objects.filter(return_header=header).count(),
        )
        key = f"rb-correction-{self.token}"
        with patch.object(StockMovement.objects, "create",
                          side_effect=RuntimeError("injected supplier stock failure")):
            with self.assertRaisesRegex(RuntimeError, "injected supplier stock failure"):
                correct_posted_return_piece_set(
                    return_id=header.pk,
                    changes={str(line.pk): {"add_pieces": [{
                        "status": "accepted",
                        "source_customer_piece_id": source_pieces[1].pk,
                    }]}},
                    reason="اختبار التراجع الذري للمورد", actor_id=123, request_key=key,
                )
        line.refresh_from_db()
        after = (
            line.requested_quantity, line.accepted_quantity, line.rejected_quantity,
            ReturnCalculation.objects.get(return_line=line).customer_due,
            supplier_available_credit(supplier_id=supplier.pk),
            StockMovement.objects.filter(return_header=header).count(),
            SupplierBalanceTransaction.objects.filter(return_header=header).count(),
        )
        self.assertEqual(after, before)
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 1)
        self.assertFalse(ReturnPieceDetail.objects.filter(
            return_line=line, source_customer_piece=source_pieces[1],
        ).exists())
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=header.pk,
            details__request_key=key,
        ).exists())

    def test_supplier_piece_correction_rejects_negative_database_stock(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return_piece_set

        supplier = Supplier.objects.create(code=f"NEG-{self.token}", name="Negative Stock Supplier")
        source, source_pieces = self._posted_customer_source(supplier, 3)
        header = ReturnHeader.objects.create(
            return_no=f"PR-NEG-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="Customer return source",
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, requested_quantity=1,
            original_unit_price=20, source_customer_return_line=source,
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, supplier=supplier,
            piece_code=_next_piece_code(date(2026, 2, 1)),
            source_customer_piece=source_pieces[0],
        )
        inspect_return_pieces(return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"neg-post-{self.token}")
        rows = StockMovement.objects.filter(warehouse=self.warehouse, item=self.item)
        balance = sum((m.quantity * m.direction for m in rows.all()), Decimal("0"))
        if balance > 0:
            StockMovement.objects.create(
                warehouse=self.warehouse, item=self.item, movement_type="sales_issue",
                quantity=balance, direction=-1, unit_cost="7.5000",
                reference_no=f"NEG-SETUP-{self.token}",
            )
        self.assertEqual(sum((m.quantity * m.direction for m in rows.all()), Decimal("0")), 0)
        before_count = rows.count()
        before_credit = supplier_available_credit(supplier_id=supplier.pk)
        key = f"neg-correction-{self.token}"
        with self.assertRaises(ValidationError):
            correct_posted_return_piece_set(
                return_id=header.pk,
                changes={str(line.pk): {"add_pieces": [{
                    "status": "accepted", "source_customer_piece_id": source_pieces[1].pk,
                }]}},
                reason="منع المخزون السالب", actor_id=123, request_key=key,
            )
        line.refresh_from_db()
        self.assertEqual(line.accepted_quantity, Decimal("1"))
        self.assertEqual(rows.count(), before_count)
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), before_credit)
        self.assertFalse(ReturnPieceDetail.objects.filter(
            return_line=line, source_customer_piece=source_pieces[1],
        ).exists())
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=header.pk, details__request_key=key,
        ).exists())

    def test_purchase_return_locks_supplier_before_warehouse(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        supplier = Supplier.objects.create(code=f"LOCK-S-{self.token}", name="Lock Order Supplier")
        source, pieces = self._posted_customer_source(supplier, 1)
        header = ReturnHeader.objects.create(return_no=f"LOCK-PR-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse, request_date=date(2026,2,10),
            original_invoice_date=date(2026,2,1), no_invoice_reason="Customer return source")
        line = ReturnLine.objects.create(return_header=header, item=self.item, source_customer_return_line=source,
            requested_quantity=1, original_unit_price=20)
        piece = ReturnPieceDetail.objects.create(return_line=line, supplier=supplier, source_customer_piece=pieces[0],
            piece_code=_next_piece_code(date(2026,2,1)))
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=[{"id":piece.pk,"inspection_status":"accepted"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026,2,10))
        approve_return(return_id=header.pk)
        with CaptureQueriesContext(connection) as captured:
            post_return(return_id=header.pk, idempotency_key=f"lock-post-{self.token}")
        sql = [query["sql"].lower() for query in captured]
        source_lock = next(i for i, query in enumerate(sql) if 'from "return_lines"' in query and "for update" in query and str(source.pk) in query)
        supplier_lock = next(i for i, query in enumerate(sql) if 'from "suppliers"' in query and "for update" in query)
        warehouse_lock = next(i for i, query in enumerate(sql) if 'from "warehouses"' in query and "for update" in query)
        self.assertLess(source_lock, supplier_lock)
        self.assertLess(supplier_lock, warehouse_lock)

    def test_purchase_return_reduces_stock_and_preserves_original_cost(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        supplier = Supplier.objects.create(code=f"S-{self.token}", name="Test Supplier")
        source, pieces = self._posted_customer_source(supplier, 2)
        header = ReturnHeader.objects.create(return_no=f"PR-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse, request_date=date(2026,2,10),
            original_invoice_date=date(2026,2,1), no_invoice_reason="Customer return source")
        line = ReturnLine.objects.create(return_header=header, item=self.item, source_customer_return_line=source,
            requested_quantity=2, original_unit_price=20)
        returned = [ReturnPieceDetail.objects.create(return_line=line, supplier=supplier,
            source_customer_piece=p, piece_code=_next_piece_code(date(2026,2,1))) for p in pieces]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=[
            {"id":returned[0].pk,"inspection_status":"accepted"},
            {"id":returned[1].pk,"inspection_status":"rejected","rejection_reason":"تالف"}])
        calculate_return(return_id=header.pk, calculation_date=date(2026,2,10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"purchase-post-{self.token}")
        movement = StockMovement.objects.get(return_header=header)
        self.assertEqual(movement.direction, -1)
        self.assertEqual(movement.quantity, Decimal("1.000"))
        self.assertEqual(movement.unit_cost, Decimal("7.5000"))
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("20.00"))
        use_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("5.00"),
            document_reference=f"SUP-SET-{self.token}", idempotency_key=f"sup-use-{self.token}",
        )
        refund_supplier_credit(
            supplier_id=supplier.pk, amount=Decimal("3.00"),
            refund_no=f"SUP-RF-{self.token}", payment_method="bank",
            idempotency_key=f"sup-refund-{self.token}",
        )
        self.assertEqual(supplier_available_credit(supplier_id=supplier.pk), Decimal("12.00"))
        supplier_credit = SupplierBalanceTransaction.objects.get(
            return_header=header, transaction_type="purchase_return_credit"
        )
        settlement = SupplierCreditSettlement.objects.get(document_reference=f"SUP-SET-{self.token}")
        supplier_refund = SupplierRefund.objects.get(refund_no=f"SUP-RF-{self.token}")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SupplierBalanceTransaction.objects.filter(pk=supplier_credit.pk).update(amount="19.00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SupplierCreditSettlement.objects.filter(pk=settlement.pk).update(amount="4.00")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SupplierRefund.objects.filter(pk=supplier_refund.pk).update(amount="2.00")



    def test_audited_posted_customer_return_can_add_piece_and_reconcile_stock_and_credit(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return_piece_set

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, piece_code=_next_piece_code(date(2026, 2, 1)),
        )
        inspect_return_pieces(
            return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}],
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"piece-add-post-{self.token}")

        result = correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"add_pieces": [{
                "status": "accepted", "reason": "", "consumption_date_basis": "invoice",
            }]}},
            reason="إضافة قطعة فاتت عند تسجيل المرتجع",
            actor_id=123,
            request_key=f"piece-add-{self.token}",
        )
        self.assertEqual(result.status, "posted")
        retry = correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"add_pieces": [{
                "status": "accepted", "reason": "", "consumption_date_basis": "invoice",
            }]}},
            reason="إضافة قطعة فاتت عند تسجيل المرتجع",
            actor_id=123, request_key=f"piece-add-{self.token}",
        )
        self.assertEqual(retry.pk, header.pk)
        with self.assertRaises(ValidationError):
            correct_posted_return_piece_set(
                return_id=header.pk,
                changes={str(line.pk): {"add_pieces": [{"status": "rejected", "reason": "تالف"}]}},
                reason="إضافة قطعة فاتت عند تسجيل المرتجع",
                actor_id=123, request_key=f"piece-add-{self.token}",
            )
        line.refresh_from_db()
        self.assertEqual(line.requested_quantity, Decimal("2.000"))
        self.assertEqual(line.accepted_quantity, Decimal("2.000"))
        self.assertEqual(line.rejected_quantity, Decimal("0.000"))
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(calculation.accepted_gross, Decimal("40.00"))
        self.assertEqual(calculation.consumption_amount, Decimal("4.00"))
        self.assertEqual(calculation.customer_due, Decimal("36.00"))
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 2)
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=header, transaction_type="adjustment",
            ).count(), 1,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                entity_type="return", entity_id=header.pk, action="piece_set_corrected",
            ).count(), 1,
        )

    def test_audited_posted_customer_return_can_delete_piece_with_compensating_entries(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return_piece_set

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        pieces = [
            ReturnPieceDetail.objects.create(
                return_line=line, piece_code=_next_piece_code(date(2026, 2, 1)),
            ) for _ in range(2)
        ]
        inspect_return_pieces(
            return_id=header.pk, line_id=line.pk,
            pieces=[{"id": item.pk, "inspection_status": "accepted"} for item in pieces],
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"piece-delete-post-{self.token}")

        with self.assertRaises(ValidationError):
            correct_posted_return_piece_set(
                return_id=header.pk,
                changes={str(line.pk): {"delete_piece_ids": [p.pk for p in pieces]}},
                reason="لا يمكن تفريغ سطر المرتجع",
                actor_id=123, request_key=f"piece-delete-all-{self.token}",
            )
        line.refresh_from_db()
        self.assertEqual(line.requested_quantity, Decimal("2.000"))
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 2)
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=header.pk,
            action="piece_set_corrected",
        ).exists())

        correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"delete_piece_ids": [pieces[0].pk]}},
            reason="حذف قطعة مكررة من المرتجع",
            actor_id=123,
            request_key=f"piece-delete-{self.token}",
        )
        line.refresh_from_db()
        self.assertEqual(line.requested_quantity, Decimal("1.000"))
        self.assertEqual(line.accepted_quantity, Decimal("1.000"))
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 1)
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(calculation.accepted_gross, Decimal("20.00"))
        self.assertEqual(calculation.consumption_amount, Decimal("2.00"))
        self.assertEqual(calculation.customer_due, Decimal("18.00"))
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=header, transaction_type="adjustment",
                direction=-1,
            ).count(), 1,
        )
        audit = AuditLog.objects.get(
            entity_type="return", entity_id=header.pk, action="piece_set_corrected",
        )
        self.assertEqual(audit.details["pieces"][0]["operation"], "delete")
        self.assertEqual(audit.details["pieces"][0]["piece_id"], pieces[0].pk)


    def test_posted_return_correction_rejects_existing_settlement_without_changes(self):
        from .services.return_corrections import correct_posted_return
        from .services.return_settlements import create_return_settlement

        supplier = Supplier.objects.create(code=f"GUARD-SET-{self.token}", name="Guard Supplier")
        source, _ = self._posted_customer_source(supplier, 2)
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance, is_active) "
                "VALUES (%s, %s, 'cash', 'EGP', 100, true) RETURNING id",
                [f"GUARD-CASH-{self.token}", "Correction guard cash"],
            )
            account_id = cursor.fetchone()[0]
        create_return_settlement(
            return_id=source.return_header_id, cash_amount=Decimal("1.00"),
            financial_account_id=account_id, goods_lines=[],
            idempotency_key=f"guard-settle-{self.token}",
        )
        original_price = source.original_unit_price
        with self.assertRaisesMessage(ValidationError, "لا يمكن تصحيح السعر أو الكمية لمرتجع له سند تسوية"):
            correct_posted_return(
                return_id=source.return_header_id,
                changes={source.pk: {"original_unit_price": "21.00"}},
                reason="اختبار منع التصحيح بعد التسوية", actor_id=123,
                request_key=f"guard-settle-correction-{self.token}",
            )
        source.refresh_from_db()
        self.assertEqual(source.original_unit_price, original_price)
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=source.return_header_id,
            action="price_corrected", details__request_key=f"guard-settle-correction-{self.token}",
        ).exists())

    def test_posted_customer_return_correction_rejects_dependent_supplier_return(self):
        from .services.return_corrections import correct_posted_return

        supplier = Supplier.objects.create(code=f"GUARD-DEP-{self.token}", name="Dependent Supplier")
        source, _ = self._posted_customer_source(supplier, 2)
        dependent = ReturnHeader.objects.create(
            return_no=f"DEP-PR-{self.token}", return_type="purchase",
            supplier=supplier, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), status="received",
            original_invoice_date=date(2026, 2, 1),
            no_invoice_reason="مرتجع مورد تابع",
        )
        ReturnLine.objects.create(
            return_header=dependent, item=self.item,
            source_customer_return_line=source, requested_quantity="1.000",
            original_unit_price="20.00",
        )
        with self.assertRaisesMessage(ValidationError, "راجع مرتجعات المورد التابعة أو المحجوزة"):
            correct_posted_return(
                return_id=source.return_header_id,
                changes={source.pk: {"original_unit_price": "21.00"}},
                reason="اختبار منع التصحيح مع مرتجع مورد تابع", actor_id=123,
                request_key=f"guard-dependent-correction-{self.token}",
            )
        source.refresh_from_db()
        self.assertEqual(source.original_unit_price, Decimal("20.00"))
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=source.return_header_id,
            action="price_corrected", details__request_key=f"guard-dependent-correction-{self.token}",
        ).exists())

    def test_posted_return_correction_rolls_back_all_changes_after_stock_write_failure(self):
        from unittest.mock import patch
        from .services.return_corrections import correct_posted_return

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="1.000",
            rejection_reason="فحص غير مطابق",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"rollback-post-{self.token}")

        line.refresh_from_db()
        before_line = (line.accepted_quantity, line.rejected_quantity, line.rejection_reason)
        before_calculation = ReturnCalculation.objects.get(return_line=line)
        before_due = before_calculation.customer_due
        before_stock_count = StockMovement.objects.filter(return_header=header).count()
        before_ledger_count = CustomerBalanceTransaction.objects.filter(return_header=header).count()
        request_key = f"rollback-correction-{self.token}"
        with patch.object(StockMovement.objects, "create", side_effect=RuntimeError("injected stock write failure")):
            with self.assertRaisesRegex(RuntimeError, "injected stock write failure"):
                correct_posted_return(
                    return_id=header.pk,
                    changes={line.pk: {"accepted_quantity": "2.000", "rejected_quantity": "0.000", "rejection_reason": ""}},
                    reason="اختبار التراجع الذري", actor_id=123, request_key=request_key,
                )

        line.refresh_from_db()
        after_calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual((line.accepted_quantity, line.rejected_quantity, line.rejection_reason), before_line)
        self.assertEqual(after_calculation.customer_due, before_due)
        self.assertEqual(StockMovement.objects.filter(return_header=header).count(), before_stock_count)
        self.assertEqual(CustomerBalanceTransaction.objects.filter(return_header=header).count(), before_ledger_count)
        self.assertFalse(AuditLog.objects.filter(
            entity_type="return", entity_id=header.pk,
            action__in=["correction_started", "price_corrected"],
            details__request_key=request_key,
        ).exists())


class ReturnApiIntegrationTests(PostgreSQLSchemaSmokeTests):
    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        from django.contrib.auth.models import Group, Permission
        user = get_user_model().objects.create_user(
            username=f"api-{self.token}", password="test-password"
        )
        role = Group.objects.create(name=f"api-operator-{self.token}")
        role.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        user.groups.add(role)
        self.client = APIClient()
        self.client.force_authenticate(user=user)

    def test_detailed_reports_filter_and_expose_inspection_and_consumption(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="3.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(return_id=header.pk, line_id=line.pk,
                            accepted_quantity="2.000", rejected_quantity="1.000",
                            rejection_reason="تالف")
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        params = {"date_from": "2026-02-10", "date_to": "2026-02-10",
                  "branch_id": self.branch.pk}
        inspection = self.client.get("/api/reports/returns/detailed/", dict(params, mode="inspection"))
        self.assertEqual(inspection.status_code, 200, inspection.data)
        row = next(row for row in inspection.data["rows"] if row[0] == header.return_no)
        self.assertEqual(row[11], "تالف")
        consumption = self.client.get("/api/reports/returns/detailed/", dict(params, mode="consumption"))
        self.assertEqual(consumption.status_code, 200, consumption.data)
        row = next(row for row in consumption.data["rows"] if row[0] == header.return_no)
        self.assertEqual(row[11:13], ["4.00", "36.00"])
        empty = self.client.get("/api/reports/returns/detailed/", dict(params, branch_id=self.other_branch.pk))
        self.assertFalse(any(row[0] == header.return_no for row in empty.data["rows"]))
        invalid = self.client.get("/api/reports/returns/detailed/", dict(params, mode="unknown"))
        self.assertEqual(invalid.status_code, 400)

    def test_supplier_origin_report_traces_customer_and_settlement_report_shows_open_due(self):
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10.0000")
        source_header = self.create_return(warehouse=self.warehouse)
        source = ReturnLine.objects.create(
            return_header=source_header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00", original_unit_cost="7.5000")
        inspect_return_line(return_id=source_header.pk, line_id=source.pk, accepted_quantity="2", rejected_quantity="0")
        calculate_return(return_id=source_header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=source_header.pk)
        post_return(return_id=source_header.pk, idempotency_key=f"report-post-{self.token}")
        supplier = Supplier.objects.create(code=f"RPT-{self.token}", name="Report supplier")
        purchase = ReturnHeader.objects.create(
            return_no=f"PR-RPT-{self.token}", return_type="purchase", supplier=supplier,
            branch=self.branch, warehouse=self.warehouse, request_date=date(2026, 2, 10),
            original_invoice_date=date(2026, 1, 10), no_invoice_reason="بضاعة مرتجعة من العميل")
        ReturnLine.objects.create(return_header=purchase, item=self.item,
                                  source_customer_return_line=source, requested_quantity="1", accepted_quantity="1",
                                  original_unit_price="20")
        params = {"date_from": "2026-02-10", "date_to": "2026-02-10", "branch_id": self.branch.pk}
        origin = self.client.get("/api/reports/returns/detailed/", dict(params, mode="supplier-origin"))
        self.assertEqual(origin.status_code, 200, origin.data)
        row = next(row for row in origin.data["rows"] if row[0] == purchase.return_no)
        self.assertEqual(row[15:18], [source_header.return_no, self.customer.name, "2026-02-10"])
        self.assertEqual(row[9:11], ["1.000", "0.000"])
        self.assertEqual(origin.data["columns"][18], "إجمالي الكمية المقبولة في سطر مرتجع العميل")
        self.assertEqual(row[18], "2.000")
        settlement = self.client.get("/api/reports/returns/detailed/", dict(params, mode="settlement"))
        self.assertEqual(settlement.status_code, 200, settlement.data)
        row = next(row for row in settlement.data["rows"] if row[0] == source_header.return_no)
        self.assertEqual(row[4], "36.00")
        self.assertEqual([Decimal(value) for value in row[6:8]], [Decimal("0"), Decimal("0")])
        self.assertEqual(row[8:], ["36.00", "لم تتم التسوية"])
        from .services.return_settlements import create_return_settlement
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance, is_active) "
                "VALUES (%s, %s, 'cash', 'EGP', 100, true) RETURNING id",
                [f"RPT-CASH-{self.token}", "Report cash"])
            account_id = cursor.fetchone()[0]
        barter = dict(return_id=source_header.pk, cash_amount=Decimal("10"), financial_account_id=account_id,
            goods_lines=[{"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                          "quantity": "1", "unit_sale_price": "10"}],
            idempotency_key=f"report-settle-{self.token}")
        first = create_return_settlement(**barter)
        retry = create_return_settlement(**{**barter, "cash_amount": "10.00", "goods_lines": [
            {"item_id": str(self.item.pk), "warehouse_id": str(self.warehouse.pk),
             "quantity": "1.000", "unit_sale_price": "10.00"}]})
        self.assertEqual(first, retry)
        with self.assertRaisesMessage(ValidationError, "بيانات تسوية مختلفة"):
            create_return_settlement(**{**barter, "goods_lines": [
                {**barter["goods_lines"][0], "unit_sale_price": "11"}]})
        settled = self.client.get("/api/reports/returns/detailed/", dict(params, mode="settlement"))
        self.assertEqual(settled.status_code, 200, settled.data)
        row = next(row for row in settled.data["rows"] if row[0] == source_header.return_no)
        self.assertEqual([Decimal(value) for value in row[6:9]], [Decimal("10"), Decimal("10"), Decimal("16")])
        self.assertEqual(row[9], "تسوية جزئية")

        # Exercise the public API boundary as well as the service-level idempotency.
        api_header = self.create_return(
            return_no=f"SR-API-SETTLE-{self.token}", warehouse=self.warehouse,
        )
        api_line = ReturnLine.objects.create(
            return_header=api_header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(return_id=api_header.pk, line_id=api_line.pk,
                            accepted_quantity="2.000", rejected_quantity="0.000")
        calculate_return(return_id=api_header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=api_header.pk)
        post_return(return_id=api_header.pk, idempotency_key=f"api-settle-post-{self.token}")
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO financial_accounts (code, name, account_type, currency_code, opening_balance, is_active) "
                "VALUES (%s, %s, 'cash', 'EGP', 100, true) RETURNING id",
                [f"API-SETTLE-CASH-{self.token}", "API settlement cash"])
            api_account_id = cursor.fetchone()[0]
        api_payload = {
            "return_id": api_header.pk,
            "cash_amount": "10.00",
            "financial_account_id": api_account_id,
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "1.000", "unit_sale_price": "10.00",
            }],
            "idempotency_key": f"api-return-settle-{self.token}",
        }
        first_api = self.client.post("/api/return-settlements/", api_payload, format="json")
        self.assertEqual(first_api.status_code, 201, first_api.data)
        retry_api = self.client.post("/api/return-settlements/", api_payload, format="json")
        self.assertEqual(retry_api.status_code, 201, retry_api.data)
        self.assertEqual(first_api.data, retry_api.data)
        self.assertEqual(first_api.data["cash_amount"], "10.00")
        self.assertEqual(first_api.data["goods_amount"], "10.00")
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=api_header, transaction_type__in=["cash_refund", "purchase_use"],
                direction=-1,
            ).count(), 2,
        )
        self.assertEqual(
            StockMovement.objects.filter(
                return_header=api_header, reference_no__startswith=f"RSET-{api_header.pk:08d}-GOODS-",
            ).count(), 1,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                entity_type="return_settlement", entity_id=first_api.data["id"], action="posted",
            ).count(), 1,
        )


    def test_customer_credit_api_use_retry_is_idempotent_and_rejects_changed_payload(self):
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment",
            amount="50.00", direction=1,
            reference_no=f"API-CREDIT-OPEN-{self.token}",
            idempotency_key=f"api-credit-open-{self.token}",
        )
        url = f"/api/customers/{self.customer.pk}/credit/"
        payload = {
            "operation": "use",
            "amount": "20.00",
            "document_reference": f"SALE-USE-{self.token}",
            "idempotency_key": f"api-credit-use-{self.token}",
        }
        first = self.client.post(url, payload, format="json")
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(first.data, retry.data)
        self.assertEqual(first.data["amount"], "20.00")
        self.assertEqual(self.client.get(url).data["available_credit"], "30.00")
        self.assertEqual(CustomerBalanceTransaction.objects.filter(
            customer=self.customer, transaction_type="purchase_use",
            idempotency_key=payload["idempotency_key"],
        ).count(), 1)
        changed = self.client.post(
            url, {**payload, "amount": "25.00"}, format="json",
        )
        self.assertEqual(changed.status_code, 400, changed.data)
        self.assertEqual(self.client.get(url).data["available_credit"], "30.00")
        missing = self.client.post(f"/api/customers/999999999/credit/", payload, format="json")
        self.assertEqual(missing.status_code, 404, missing.data)

    def test_authenticated_operator_can_create_and_read_a_return(self):
        response = self.client.post("/api/returns/", {
            "return_type": "sales",
            "invoice_id": self.invoice.pk,
            "return_no": f"API-SR-{self.token}",
            "request_date": "2026-02-10",
            "warehouse_id": self.warehouse.pk,
            "lines": [{
                "source_line_id": self.invoice_line.pk,
                "requested_quantity": "2.000",
                "pieces": [{}, {}],
            }],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return_id = response.data["id"]
        detail = self.client.get(f"/api/returns/{return_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["lines"][0]["requested_quantity"], "2.000")
        self.assertEqual(detail.data["lines"][0]["original_unit_cost"], "7.5000")

    def test_multi_invoice_preserves_user_selected_primary_invoice(self):
        second = SalesInvoice.objects.create(
            invoice_no=f"SI2-{self.token}", customer=self.customer, branch=self.branch,
            invoice_date=date(2026, 1, 20), status="posted", total_amount="40.00",
        )
        second_line = SalesInvoiceLine.objects.create(
            invoice=second, item=self.item, quantity="2", unit_price="20", original_unit_cost="7.5",
        )
        response = self.client.post("/api/returns/", {
            "return_type": "sales", "invoice_ids": [second.pk, self.invoice.pk],
            "return_no": f"MULTI-{self.token}", "request_date": "2026-02-10",
            "warehouse_id": self.warehouse.pk,
            "lines": [
                {"source_line_id": second_line.pk, "requested_quantity": "1", "pieces": [{}]},
                {"source_line_id": self.invoice_line.pk, "requested_quantity": "1", "pieces": [{}]},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        header = ReturnHeader.objects.get(pk=response.data["id"])
        self.assertEqual(header.original_sales_invoice_id, second.pk)
        self.assertEqual(header.original_invoice_date, second.invoice_date)
        self.assertEqual(header.external_invoice_no, second.invoice_no)

    def test_internal_and_external_invoice_lines_in_same_sales_return(self):
        response = self.client.post("/api/returns/", {
            "return_type": "sales", "invoice_id": self.invoice.pk,
            "return_no": f"MIXED-{self.token}", "request_date": "2026-02-10",
            "warehouse_id": self.warehouse.pk,
            "lines": [
                {"source_line_id": self.invoice_line.pk, "requested_quantity": "1", "pieces": [{}]},
                {"item_id": self.item.pk, "requested_quantity": "1", "unit_price": "25",
                 "unit_cost": "8", "external_invoice_no": "EXT-MIXED",
                 "original_invoice_date": "2026-01-25", "pieces": [{}]},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        lines = response.data["lines"]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["source_invoice_id"], self.invoice.pk)
        self.assertEqual(lines[1]["external_invoice_no"], "EXT-MIXED")
        self.assertEqual(lines[1]["original_invoice_date"], "2026-01-25")

    def test_return_piece_details_are_saved_and_returned(self):
        from .models import ItemSupplierLink, ReturnPieceDetail
        supplier = Supplier.objects.create(code=f"PIECE-{self.token}", name="Piece supplier")
        ItemSupplierLink.objects.create(item=self.item, supplier=supplier)
        payload = {"return_type":"sales", "invoice_id":self.invoice.pk,
                   "return_no":f"PIECE-SR-{self.token}", "request_date":"2026-02-10",
                   "warehouse_id":self.warehouse.pk,
                   "lines":[{"source_line_id":self.invoice_line.pk,"requested_quantity":"2",
                             "pieces":[{"piece_code":"26-02-009876","production_date":"2026-01-01","supplier_id":supplier.pk},
                                       {"piece_code":"","production_date":"2026-01-02","supplier_id":supplier.pk}]}]}
        response = self.client.post("/api/returns/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        pieces = response.data["lines"][0]["pieces"]
        self.assertEqual(len(pieces), 2)
        self.assertEqual(pieces[0]["piece_code"], "26-02-009876")
        self.assertEqual(pieces[0]["supplier_id"], supplier.pk)
        self.assertTrue(pieces[1]["piece_code"].startswith("26-02-"))
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line_id=response.data["lines"][0]["id"]).count(), 2)

    def test_external_invoice_after_return_date_is_rejected_without_saving(self):
        payload = {
            "return_type": "sales", "customer_id": self.customer.pk,
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "return_no": f"FUTURE-{self.token}", "request_date": "2026-02-10",
            "no_invoice_reason": "External invoice",
            "lines": [{"item_id": self.item.pk, "requested_quantity": "1",
                       "unit_price": "20", "unit_cost": "7", "pieces": [{}],
                       "external_invoice_no": "EXT-FUTURE",
                       "original_invoice_date": "2026-02-11"}],
        }
        response = self.client.post("/api/returns/", payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ReturnHeader.objects.filter(return_no=payload["return_no"]).exists())

    def test_item_lookup_exposes_warranty_and_type(self):
        self.item.item_type = "electrical"
        self.item.warranty_months = 12
        self.item.save(update_fields=["item_type", "warranty_months"])
        response = self.client.get("/api/lookups/", {"kind": "items"})
        self.assertEqual(response.status_code, 200)
        row = next(row for row in response.data if row["id"] == self.item.pk)
        self.assertEqual(row["item_type"], "electrical")
        self.assertEqual(row["warranty_months"], 12)

    def test_external_invoice_metadata_round_trips_per_line(self):
        other = Item.objects.create(
            code=f"EXT-{self.token}", name="External invoice item",
            unit=self.item.unit,
        )
        response = self.client.post("/api/returns/", {
            "return_type": "sales", "customer_id": self.customer.pk,
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "return_no": f"EXT-SR-{self.token}", "request_date": "2026-02-10",
            "no_invoice_reason": "External invoices",
            "lines": [
                {"item_id": self.item.pk, "requested_quantity": "1", "unit_price": "20",
                 "unit_cost": "7", "pieces": [{}], "external_invoice_no": "EXT-001",
                 "original_invoice_date": "2026-01-10"},
                {"item_id": other.pk, "requested_quantity": "1", "unit_price": "30",
                 "unit_cost": "9", "pieces": [{}], "external_invoice_no": "EXT-002",
                 "original_invoice_date": "2026-01-20"},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        detail = self.client.get(f"/api/returns/{response.data['id']}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(
            [(line["external_invoice_no"], line["original_invoice_date"]) for line in detail.data["lines"]],
            [("EXT-001", "2026-01-10"), ("EXT-002", "2026-01-20")],
        )

    def test_new_return_piece_does_not_require_item_level_consumption_basis(self):
        response = self.client.post("/api/returns/", {
            "return_type": "sales", "invoice_id": self.invoice.pk,
            "return_no": f"NO-BASIS-{self.token}", "request_date": "2026-02-10",
            "warehouse_id": self.warehouse.pk,
            "lines": [{"source_line_id": self.invoice_line.pk, "requested_quantity": "1",
                       "pieces": [{}]}],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        piece = response.data["lines"][0]["pieces"][0]
        self.assertIsNone(piece["production_date"])
        self.assertEqual(piece["consumption_date_basis"], "invoice")

    def test_piece_inspection_and_production_date_consumption(self):
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026,1,1), is_active=True)
        ItemConsumptionTier.objects.create(rule=rule, month_number=1, value_type="percent", value="10")
        ItemConsumptionTier.objects.create(rule=rule, month_number=2, value_type="percent", value="20")
        response = self.client.post("/api/returns/", {
            "return_type":"sales", "invoice_id":self.invoice.pk, "return_no":f"CALC-{self.token}",
            "request_date":"2026-02-10", "warehouse_id":self.warehouse.pk,
            "lines":[{"source_line_id":self.invoice_line.pk, "requested_quantity":"2",
                      "pieces":[{"production_date":"2026-01-10"},{"production_date":"2025-12-10"}]}],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        line = response.data["lines"][0]
        pieces = line["pieces"]
        inspect_return_pieces(return_id=response.data["id"], line_id=line["id"], pieces=[
            {"id":p["id"], "inspection_status":"accepted", "rejection_reason":""} for p in pieces])
        inputs = {f"piece:{p['id']}": {"date_basis": "production"} for p in pieces}
        result = calculate_return(return_id=response.data["id"], calculation_date=date(2026,2,10), manual_inputs=inputs)[0]
        self.assertEqual(result.consumption_type, "mixed")
        self.assertEqual(result.consumption_amount, Decimal("6.00"))
        snapshots = list(ReturnPieceDetail.objects.filter(return_line_id=line["id"]).order_by("id").values_list("elapsed_months","consumption_amount"))
        self.assertEqual(snapshots, [(1, Decimal("2.00")), (2, Decimal("4.00"))])

    def test_piece_consumption_basis_must_be_uniform_within_invoice(self):
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        second_item = Item.objects.create(
            code=f"I2-{self.token}", name="Second Test Item", unit=self.item.unit,
        )
        rule = ItemConsumptionRule.objects.create(item=self.item, effective_from=date(2026, 1, 1), is_active=True)
        second_rule = ItemConsumptionRule.objects.create(item=second_item, effective_from=date(2026, 1, 1), is_active=True)
        for policy in (rule, second_rule):
            ItemConsumptionTier.objects.create(rule=policy, month_number=1, value_type="percent", value="10")
            ItemConsumptionTier.objects.create(rule=policy, month_number=2, value_type="percent", value="20")
        second_invoice_line = SalesInvoiceLine.objects.create(
            invoice=self.invoice, item=second_item, quantity="2.000", unit_price="20.00", original_unit_cost="7.5000",
        )
        StockMovement.objects.create(
            warehouse=self.warehouse, item=second_item,
            movement_type="purchase_receipt", quantity="2.000",
            direction=1, unit_cost="7.5000", reference_no=f"SECOND-ITEM-{self.token}",
        )
        response = self.client.post("/api/returns/", {
            "return_type":"sales", "invoice_id":self.invoice.pk, "return_no":f"MIX-{self.token}",
            "request_date":"2026-02-10", "warehouse_id":self.warehouse.pk,
            "lines":[
                {"source_line_id":self.invoice_line.pk, "requested_quantity":"2",
                 "pieces":[{"production_date":"2025-12-10"},{"production_date":"2025-12-10"}]},
                {"source_line_id":second_invoice_line.pk, "requested_quantity":"2",
                 "pieces":[{"production_date":"2025-12-10"},{"production_date":"2025-12-10"}]},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        lines = response.data["lines"]
        self.assertEqual(len(lines), 2)
        for line in lines:
            inspect_return_pieces(return_id=response.data["id"], line_id=line["id"], pieces=[
                {"id":p["id"], "inspection_status":"accepted", "rejection_reason":""}
                for p in line["pieces"]
            ])
        pieces = [piece for line in lines for piece in line["pieces"]]
        from django.core.exceptions import ValidationError
        mixed_inputs = {f"piece:{pieces[0]['id']}":{"date_basis":"invoice"},
                        f"piece:{pieces[1]['id']}":{"date_basis":"production"}}
        with self.assertRaisesRegex(ValidationError, "توحيد أساس تاريخ الاستهلاك"):
            calculate_return(return_id=response.data["id"], calculation_date=date(2026,2,10), manual_inputs=mixed_inputs)

        # Reject a mismatch that exists only between separate invoice lines.
        cross_line_inputs = {
            f"piece:{piece['id']}": {
                "date_basis": "invoice" if index < 2 else "production",
            }
            for index, piece in enumerate(pieces)
        }
        with self.assertRaisesRegex(ValidationError, "توحيد أساس تاريخ الاستهلاك"):
            calculate_return(
                return_id=response.data["id"],
                calculation_date=date(2026, 2, 10),
                manual_inputs=cross_line_inputs,
            )
        self.assertFalse(
            ReturnPieceDetail.objects.filter(
                return_line_id__in=[line["id"] for line in lines],
                consumption_date_basis="production",
            ).exists()
        )

        unified_inputs = {f"piece:{piece['id']}":{"date_basis":"production"} for piece in pieces}
        results = calculate_return(return_id=response.data["id"], calculation_date=date(2026,2,10), manual_inputs=unified_inputs)
        self.assertEqual(len(results), 2)
        self.assertEqual([result.consumption_amount for result in results], [Decimal("8.00"), Decimal("8.00")])
        for line in lines:
            snapshots = list(ReturnPieceDetail.objects.filter(return_line_id=line["id"]).order_by("id").values_list("consumption_date_basis","consumption_amount"))
            self.assertEqual(snapshots, [("production", Decimal("4.00")), ("production", Decimal("4.00"))])

    def test_supplier_return_rejects_unlinked_stock(self):
        supplier = Supplier.objects.create(code=f"UNLINK-{self.token}", name="Supplier")
        response = self.client.post("/api/returns/", {
            "return_type":"purchase", "supplier_id":supplier.pk, "branch_id":self.branch.pk,
            "warehouse_id":self.warehouse.pk, "request_date":"2026-02-10",
            "original_invoice_date":"2026-01-10", "no_invoice_reason":"test",
            "lines":[{"item_id":self.item.pk,"requested_quantity":"1","unit_price":"20"}],
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("مرتجع العميل", response.data["error"])

    def test_purchase_return_detail_exposes_source_invoice_group(self):
        supplier = Supplier.objects.create(code=f"SUP-{self.token}", name="Test Supplier")
        invoice = PurchaseInvoice.objects.create(
            invoice_no=f"PI-{self.token}", supplier=supplier, branch=self.branch,
            warehouse=self.warehouse, invoice_date=date(2026, 1, 12),
            status="posted", total_amount="40.00",
        )
        source_line = PurchaseInvoiceLine.objects.create(
            invoice=invoice, item=self.item, quantity="2.000", unit_cost="20.00",
        )
        header = ReturnHeader.objects.create(
            return_no=f"PR-{self.token}", return_type="purchase", supplier=supplier,
            original_purchase_invoice=invoice, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10),
        )
        ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=source_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
        )
        response = self.client.get(f"/api/returns/{header.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["lines"][0]["source_invoice_id"], invoice.pk)
        self.assertEqual(response.data["lines"][0]["external_invoice_no"], invoice.invoice_no)
        self.assertEqual(response.data["lines"][0]["original_invoice_date"], invoice.invoice_date.isoformat())

    def test_external_invoice_group_can_be_edited_and_removed_as_a_unit(self):
        from .models import ReturnPieceDetail
        second_item = Item.objects.create(
            code=f"I2-{self.token}", name="Second Test Item", unit=self.item.unit,
        )
        header = ReturnHeader.objects.create(
            return_no=f"EXT-RET-{self.token}", return_type="sales", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse, request_date=date(2026, 2, 10),
            original_invoice_date=date(2026, 1, 1), external_invoice_no="EXT-OLD",
            no_invoice_reason="فاتورة خارجية",
        )
        first = ReturnLine.objects.create(
            return_header=header, item=self.item, external_invoice_no="EXT-OLD",
            original_invoice_date=date(2026, 1, 1), requested_quantity="1.000",
            original_unit_price="20.00", original_unit_cost="7.5000",
        )
        second = ReturnLine.objects.create(
            return_header=header, item=second_item, external_invoice_no="EXT-DELETE",
            original_invoice_date=date(2026, 1, 2), requested_quantity="1.000",
            original_unit_price="15.00", original_unit_cost="5.0000",
        )
        ReturnPieceDetail.objects.create(return_line=first, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+6:06d}")
        ReturnPieceDetail.objects.create(return_line=second, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+7:06d}")
        edited = self.client.patch(f"/api/returns/{header.pk}/", {
            "action":"update_external_invoice", "old_external_invoice_no":"EXT-OLD",
            "old_original_invoice_date":"2026-01-01", "external_invoice_no":"EXT-NEW",
            "original_invoice_date":"2026-01-03",
        }, format="json")
        self.assertEqual(edited.status_code, 200, edited.data)
        first.refresh_from_db()
        header.refresh_from_db()
        self.assertEqual(first.external_invoice_no, "EXT-NEW")
        self.assertEqual(first.original_invoice_date, date(2026, 1, 3))
        self.assertEqual(header.external_invoice_no, "EXT-NEW")
        self.assertEqual(header.original_invoice_date, date(2026, 1, 3))
        line_update = self.client.patch(f"/api/returns/{header.pk}/", {
            "action":"update_external_line", "line_id":first.pk, "item_id":second_item.pk,
            "original_unit_price":"21.00", "original_unit_cost":"8.0000",
        }, format="json")
        self.assertEqual(line_update.status_code, 200, line_update.data)
        first.refresh_from_db()
        self.assertEqual(first.item_id, second_item.pk)
        self.assertEqual(first.original_unit_price, Decimal("21.00"))
        self.assertEqual(first.original_unit_cost, Decimal("8.0000"))
        piece = first.pieces.get()
        piece_update = self.client.patch(f"/api/returns/{header.pk}/", {
            "action":"update_piece", "line_id":first.pk, "piece_id":piece.pk,
            "piece_code":"26-02-123456", "production_date":"2026-01-02",
        }, format="json")
        self.assertEqual(piece_update.status_code, 200, piece_update.data)
        piece.refresh_from_db()
        self.assertEqual(piece.piece_code, "26-02-123456")
        self.assertEqual(piece.production_date, date(2026, 1, 2))
        removed = self.client.patch(f"/api/returns/{header.pk}/", {
            "action":"remove_invoice", "external_invoice_no":"EXT-NEW",
            "original_invoice_date":"2026-01-03",
        }, format="json")
        self.assertEqual(removed.status_code, 200, removed.data)
        self.assertFalse(ReturnLine.objects.filter(pk=first.pk).exists())
        self.assertTrue(ReturnLine.objects.filter(pk=second.pk).exists())
        header.refresh_from_db()
        self.assertEqual(header.external_invoice_no, "EXT-DELETE")
        self.assertEqual(header.original_invoice_date, date(2026, 1, 2))

    def test_open_return_line_can_be_removed_with_piece_history_audit(self):
        from .models import ReturnPieceDetail, AuditLog
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, piece_code=f"26-02-{int(self.token[:6], 16) % 800000 + 100000:06d}",
            original_invoice_line_id=self.invoice_line.pk,
        )
        second_item = Item.objects.create(code=f"IX-{self.token}", name="Second Return Item", unit=self.item.unit)
        second_source = SalesInvoiceLine.objects.create(
            invoice=self.invoice, item=second_item, quantity="1.000", unit_price="10.00", original_unit_cost="3.0000",
        )
        keep = ReturnLine.objects.create(
            return_header=header, item=second_item, original_invoice_line_id=second_source.pk,
            requested_quantity="1.000", original_unit_price="10.00", original_unit_cost="3.0000",
        )
        keep_piece = ReturnPieceDetail.objects.create(
            return_line=keep, piece_code=f"26-02-{int(self.token[:6], 16) % 800000 + 100001:06d}",
            original_invoice_line_id=second_source.pk,
        )
        response = self.client.patch(f"/api/returns/{header.pk}/", {"action":"remove_line","line_id":line.pk}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(ReturnLine.objects.filter(pk=line.pk).exists())
        self.assertFalse(ReturnPieceDetail.objects.filter(pk=piece.pk).exists())
        self.assertTrue(ReturnLine.objects.filter(pk=keep.pk).exists())
        self.assertTrue(ReturnPieceDetail.objects.filter(pk=keep_piece.pk).exists())
        self.assertTrue(AuditLog.objects.filter(entity_type="return", entity_id=header.pk, action="lines_removed").exists())

    def test_open_return_invoice_can_be_removed_without_touching_other_invoice_lines(self):
        from .models import ReturnPieceDetail, AuditLog
        second = SalesInvoice.objects.create(
            invoice_no=f"SI2-{self.token}", customer=self.customer, branch=self.branch,
            invoice_date=date(2026, 1, 15), status="posted", total_amount="50.00",
        )
        second_line = SalesInvoiceLine.objects.create(
            invoice=second, item=self.item, quantity="2.000", unit_price="25.00", original_unit_cost="8.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        remove = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        keep = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=second_line.pk,
            requested_quantity="1.000", original_unit_price="25.00", original_unit_cost="8.0000",
        )
        ReturnPieceDetail.objects.create(return_line=remove, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+2:06d}", original_invoice_line_id=self.invoice_line.pk)
        ReturnPieceDetail.objects.create(return_line=keep, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+3:06d}", original_invoice_line_id=second_line.pk)
        response = self.client.patch(f"/api/returns/{header.pk}/", {"action":"remove_invoice","invoice_id":self.invoice.pk}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(ReturnLine.objects.filter(pk=keep.pk).exists())
        self.assertFalse(ReturnLine.objects.filter(pk=remove.pk).exists())
        header.refresh_from_db()
        self.assertEqual(header.original_sales_invoice_id, second.pk)
        self.assertTrue(AuditLog.objects.filter(entity_type="return", entity_id=header.pk, action="invoice_removed").exists())

    def test_open_return_quantity_edit_adjusts_piece_records_and_checks_source_limit(self):
        from .models import ReturnPieceDetail
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        ReturnPieceDetail.objects.create(return_line=line, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+4:06d}", original_invoice_line_id=self.invoice_line.pk)
        ReturnPieceDetail.objects.create(return_line=line, piece_code=f"26-02-{int(self.token[:6],16)%800000+100000+5:06d}", original_invoice_line_id=self.invoice_line.pk)
        response = self.client.patch(f"/api/returns/{header.pk}/", {"action":"update_quantity","line_id":line.pk,"requested_quantity":"3"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        line.refresh_from_db()
        self.assertEqual(line.requested_quantity, Decimal("3"))
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 3)
        too_many = self.client.patch(f"/api/returns/{header.pk}/", {"action":"update_quantity","line_id":line.pk,"requested_quantity":"6"}, format="json")
        self.assertEqual(too_many.status_code, 400)
        self.assertEqual(ReturnPieceDetail.objects.filter(return_line=line).count(), 3)

    def test_return_creation_rolls_back_header_lines_and_pieces_on_late_failure(self):
        from unittest.mock import patch
        from .models import ReturnPieceDetail
        return_no = f"ROLLBACK-{self.token}"
        with patch("core.api.AuditLog.objects.create", side_effect=ValueError("simulated audit failure")):
            response = self.client.post("/api/returns/", {
                "return_type": "sales", "invoice_id": self.invoice.pk,
                "return_no": return_no, "request_date": "2026-02-10",
                "warehouse_id": self.warehouse.pk,
                "lines": [{"source_line_id": self.invoice_line.pk,
                           "requested_quantity": "1", "pieces": [{}]}],
            }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(ReturnHeader.objects.filter(return_no=return_no).exists())
        self.assertFalse(ReturnLine.objects.filter(return_header__return_no=return_no).exists())
        self.assertFalse(ReturnPieceDetail.objects.filter(return_line__return_header__return_no=return_no).exists())

    def test_invalid_return_quantity_does_not_leave_a_header(self):
        return_no = f"API-BAD-{self.token}"
        response = self.client.post("/api/returns/", {
            "return_type": "sales",
            "invoice_id": self.invoice.pk,
            "return_no": return_no,
            "request_date": "2026-02-10",
            "lines": [{
                "source_line_id": self.invoice_line.pk,
                "requested_quantity": "99.000",
            }],
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ReturnHeader.objects.filter(return_no=return_no).exists())

    def test_customer_opening_receivable_is_not_available_return_credit(self):
        self.customer.opening_balance = Decimal("100.00")
        self.customer.save(update_fields=["opening_balance"])

        credit = self.client.get(f"/api/customers/{self.customer.pk}/credit/")
        self.assertEqual(credit.status_code, 200)
        self.assertEqual(credit.data["opening_balance"], "100.00")
        self.assertEqual(credit.data["available_credit"], "0.00")
        self.assertEqual(credit.data["transactions"], [])

        receivable = self.client.get(
            f"/api/party-balances/?type=customers&party_id={self.customer.pk}"
        )
        self.assertEqual(receivable.status_code, 200)
        self.assertEqual(receivable.data[0]["balance_due"], "100.00")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT available_credit FROM v_customer_credit_balances WHERE customer_id = %s",
                [self.customer.pk],
            )
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("0.00"))

        with self.assertRaisesMessage(ValidationError, "رصيد العميل المتاح"):
            use_customer_credit(
                customer_id=self.customer.pk, amount=Decimal("1.00"),
                document_reference="NO-CREDIT", idempotency_key=f"no-credit-{self.token}",
            )

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 100.00, TRUE)
                RETURNING id
                """,
                [f"NO-CREDIT-CA-{self.token}", "No Credit Refund Cashbox"],
            )
            account_id = cursor.fetchone()[0]
        refund = self.client.post(f"/api/customers/{self.customer.pk}/credit/", {
            "operation": "refund", "amount": "1.00",
            "refund_no": f"NO-CREDIT-RF-{self.token}", "payment_method": "cash",
            "financial_account_id": account_id,
            "idempotency_key": f"no-credit-refund-{self.token}",
        }, format="json")
        self.assertEqual(refund.status_code, 400, refund.data)
        self.assertFalse(CustomerRefund.objects.filter(customer=self.customer).exists())

    def test_customer_credit_api_supports_partial_use_and_financially_recorded_refund(self):
        self.customer.opening_balance = Decimal("100.00")
        self.customer.save(update_fields=["opening_balance"])
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no="API-CREDIT-OPEN",
            idempotency_key=f"api-credit-open-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 100.00, TRUE)
                RETURNING id
                """,
                [f"API-CA-{self.token}", "Customer Refund Cashbox"],
            )
            account_id = cursor.fetchone()[0]
        used = self.client.post(f"/api/customers/{self.customer.pk}/credit/", {
            "operation": "use", "amount": "30.00",
            "document_reference": "POS-INV-01", "idempotency_key": f"api-use-{self.token}",
        }, format="json")
        self.assertEqual(used.status_code, 200, used.data)
        refund_payload = {
            "operation": "refund", "amount": "20.00",
            "refund_no": f"API-RF-{self.token}", "payment_method": "cash",
            "financial_account_id": account_id,
            "idempotency_key": f"api-refund-{self.token}",
        }
        refunded = self.client.post(f"/api/customers/{self.customer.pk}/credit/", refund_payload, format="json")
        self.assertEqual(refunded.status_code, 200, refunded.data)
        repeated = self.client.post(f"/api/customers/{self.customer.pk}/credit/", refund_payload, format="json")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        balance = self.client.get(f"/api/customers/{self.customer.pk}/credit/")
        self.assertEqual(balance.status_code, 200)
        self.assertEqual(balance.data["available_credit"], "50.00")
        self.assertEqual(balance.data["opening_balance"], "100.00")
        self.assertEqual(len(balance.data["transactions"]), 3)
        opening_credit, first_movement, second_movement = balance.data["transactions"]
        self.assertEqual(opening_credit["transaction_type"], "adjustment")
        self.assertEqual(opening_credit["signed_amount"], "100.00")
        self.assertEqual(opening_credit["balance_after"], "100.00")
        self.assertEqual(first_movement["transaction_type"], "purchase_use")
        self.assertEqual(first_movement["signed_amount"], "-30.00")
        self.assertEqual(first_movement["balance_after"], "70.00")
        self.assertEqual(first_movement["document_reference"], "POS-INV-01")
        self.assertEqual(second_movement["transaction_type"], "cash_refund")
        self.assertEqual(second_movement["signed_amount"], "-20.00")
        self.assertEqual(second_movement["balance_after"], "50.00")
        self.assertEqual(second_movement["refund_no"], f"API-RF-{self.token}")
        self.assertEqual(second_movement["payment_method"], "cash")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT account_id, amount, direction, transaction_type, reference_no "
                "FROM financial_account_transactions WHERE idempotency_key = %s",
                [f"customer-credit-cash:api-refund-{self.token}"],
            )
            cash_movement = cursor.fetchone()
            self.assertEqual(cash_movement, (account_id, Decimal("20.00"), -1, "adjustment", f"API-RF-{self.token}"))
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id = %s", [account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("80.00"))

    def test_customer_cash_refund_is_rejected_when_financial_account_balance_is_insufficient(self):
        self.customer.opening_balance = Decimal("100.00")
        self.customer.save(update_fields=["opening_balance"])
        CustomerBalanceTransaction.objects.create(
            customer=self.customer, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no="API-LOW-CREDIT-OPEN",
            idempotency_key=f"api-low-credit-open-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', 5.00, TRUE)
                RETURNING id
                """,
                [f"API-LOW-{self.token}", "Insufficient Refund Cashbox"],
            )
            account_id = cursor.fetchone()[0]
        response = self.client.post(f"/api/customers/{self.customer.pk}/credit/", {
            "operation": "refund", "amount": "20.00",
            "refund_no": f"API-LOW-RF-{self.token}", "payment_method": "cash",
            "financial_account_id": account_id,
            "idempotency_key": f"api-low-refund-{self.token}",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CustomerBalanceTransaction.objects.filter(
            customer=self.customer, transaction_type="cash_refund"
        ).exists())
        self.assertEqual(customer_available_credit(customer_id=self.customer.pk), Decimal("100.00"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id = %s", [account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("5.00"))

    def test_dashboard_includes_supplier_credit_total(self):
        supplier = Supplier.objects.create(code=f"DASH-S-{self.token}", name="Dashboard Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="25.00",
            direction=1, reference_no="DASH-OPEN", idempotency_key=f"dash-sup-{self.token}",
        )
        response = self.client.get("/api/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["supplier_credit_total"], "25.00")

    def test_supplier_credit_api_supports_partial_settlement(self):
        supplier = Supplier.objects.create(code=f"API-S-{self.token}", name="API Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="40.00",
            direction=1, reference_no="OPEN-SUP", idempotency_key=f"seed-sup-{self.token}",
        )
        balance = self.client.get(f"/api/suppliers/{supplier.pk}/credit/")
        self.assertEqual(balance.status_code, 200)
        self.assertEqual(balance.data["available_credit"], "40.00")
        used = self.client.post(f"/api/suppliers/{supplier.pk}/credit/", {
            "operation": "use", "amount": "10.00",
            "document_reference": "SUP-SETTLE-01", "idempotency_key": f"api-sup-use-{self.token}",
        }, format="json")
        self.assertEqual(used.status_code, 200, used.data)
        balance = self.client.get(f"/api/suppliers/{supplier.pk}/credit/")
        self.assertEqual(balance.data["available_credit"], "30.00")

    def test_supplier_credit_rejects_overuse_without_changing_balance(self):
        supplier = Supplier.objects.create(code=f"LIMIT-S-{self.token}", name="Limited Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="40.00",
            direction=1, reference_no="OPEN-LIMIT", idempotency_key=f"seed-limit-{self.token}",
        )
        payload = {
            "operation": "use", "amount": "40.01",
            "document_reference": "SUP-OVERUSE", "idempotency_key": f"overuse-{self.token}",
        }
        before_count = SupplierBalanceTransaction.objects.filter(supplier=supplier).count()
        response = self.client.post(f"/api/suppliers/{supplier.pk}/credit/", payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(SupplierBalanceTransaction.objects.filter(supplier=supplier).count(), before_count)
        balance = self.client.get(f"/api/suppliers/{supplier.pk}/credit/")
        self.assertEqual(balance.status_code, 200)
        self.assertEqual(balance.data["available_credit"], "40.00")

    def test_supplier_credit_exact_balance_is_idempotent(self):
        supplier = Supplier.objects.create(code=f"EXACT-S-{self.token}", name="Exact Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="40.00",
            direction=1, reference_no="OPEN-EXACT", idempotency_key=f"seed-exact-{self.token}",
        )
        payload = {
            "operation": "use", "amount": "40.00",
            "document_reference": "SUP-EXACT", "idempotency_key": f"exact-use-{self.token}",
        }
        url = f"/api/suppliers/{supplier.pk}/credit/"
        first = self.client.post(url, payload, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(SupplierBalanceTransaction.objects.filter(
            supplier=supplier, transaction_type="settlement_use"
        ).count(), 1)
        balance = self.client.get(url)
        self.assertEqual(balance.data["available_credit"], "0.00")

    def test_supplier_credit_api_exact_settlement_retry_does_not_duplicate(self):
        supplier = Supplier.objects.create(code=f"API-EXACT-{self.token}", name="API Exact Supplier")
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="25.00",
            direction=1, reference_no="API-EXACT-OPEN", idempotency_key=f"api-exact-seed-{self.token}",
        )
        payload = {
            "operation": "use", "amount": "25.00",
            "document_reference": "API-EXACT-SETTLE",
            "idempotency_key": f"api-exact-use-{self.token}",
        }
        url = f"/api/suppliers/{supplier.pk}/credit/"
        first = self.client.post(url, payload, format="json")
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(SupplierBalanceTransaction.objects.filter(
            supplier=supplier, transaction_type="settlement_use",
            idempotency_key=payload["idempotency_key"],
        ).count(), 1)
        self.assertEqual(self.client.get(url).data["available_credit"], "0.00")

    def test_supplier_credit_api_combined_settlement_retry_is_atomic_and_idempotent(self):
        supplier = Supplier.objects.create(
            code=f"API-COMBO-{self.token}", name="API Combined Supplier",
        )
        SupplierBalanceTransaction.objects.create(
            supplier=supplier, transaction_type="adjustment", amount="100.00",
            direction=1, reference_no=f"API-COMBO-OPEN-{self.token}",
            idempotency_key=f"api-combo-open-{self.token}",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO financial_accounts "
                "(code, name, account_type, currency_code, opening_balance, is_active) "
                "VALUES (%s, %s, 'cash', 'EGP', 0, TRUE) RETURNING id",
                [f"API-COMBO-FA-{self.token}", "API Combined Cashbox"],
            )
            account_id = cursor.fetchone()[0]

        payload = {
            "operation": "receive_settlement",
            "cash_amount": "20.00",
            "payment_method": "cash",
            "financial_account_id": account_id,
            "document_reference": f"API-COMBO-{self.token}",
            "goods_lines": [{
                "item_id": self.item.pk,
                "warehouse_id": self.warehouse.pk,
                "quantity": "2.000",
                "unit_cost": "15.0000",
            }],
            "idempotency_key": f"api-combo-settle-{self.token}",
        }
        url = f"/api/suppliers/{supplier.pk}/credit/"
        first = self.client.post(url, payload, format="json")
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(first.data, retry.data)
        for changed in (
            {**payload, "cash_amount": "21.00"},
            {**payload, "goods_lines": [{**payload["goods_lines"][0], "quantity": "3.000"}]},
        ):
            with self.subTest(changed=changed):
                rejected = self.client.post(url, changed, format="json")
                self.assertEqual(rejected.status_code, 400, rejected.data)
        self.assertEqual(first.data["goods_amount"], "30.00")
        self.assertEqual(first.data["cash_amount"], "20.00")
        self.assertEqual(first.data["remaining_credit"], "50.00")
        self.assertEqual(self.client.get(url).data["available_credit"], "50.00")
        self.assertEqual(SupplierBalanceTransaction.objects.filter(
            supplier=supplier,
            idempotency_key__in=[
                f"api-combo-settle-{self.token}:goods",
                f"api-combo-settle-{self.token}:cash",
            ],
        ).count(), 2)
        self.assertEqual(StockMovement.objects.filter(
            idempotency_key=f"api-combo-settle-{self.token}:stock:1",
        ).count(), 1)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                [account_id],
            )
            self.assertEqual(cursor.fetchone()[0], Decimal("20.00"))
        self.assertEqual(AuditLog.objects.filter(
            entity_type="supplier", entity_id=supplier.pk,
            action="credit_settlement_received",
            details__idempotency_key=f"api-combo-settle-{self.token}",
        ).count(), 1)

    def test_consumption_policy_versions_preserve_invoice_date_snapshot_logic(self):
        tiers = [{
            "month_number": month, "value_type": "percent", "value": "10.0000"
        } for month in range(1, 13)]
        first = self.client.post("/api/consumption-policies/", {
            "item_id": self.item.pk, "effective_from": "2026-01-01",
            "effective_to": "2026-02-28", "tiers": tiers,
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        first_rule = ItemConsumptionRule.objects.get(pk=first.data["id"])

        next_tiers = [{
            "month_number": month, "value_type": "fixed", "value": "1.0000"
        } for month in range(1, 13)]
        second = self.client.post("/api/consumption-policies/", {
            "item_id": self.item.pk, "effective_from": "2026-03-01", "tiers": next_tiers,
        }, format="json")
        self.assertEqual(second.status_code, 201, second.data)
        first_rule.refresh_from_db()
        self.assertFalse(first_rule.is_active)
        self.assertEqual(first_rule.effective_to, date(2026, 2, 28))

        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        calculation = calculate_return(
            return_id=header.pk, calculation_date=date(2026, 2, 10)
        )[0]
        self.assertEqual(calculation.policy_rule_id, first_rule.pk)
        self.assertEqual(calculation.consumption_amount, Decimal("2.00"))

    def test_piece_inspection_requires_company_when_item_has_multiple_companies(self):
        from .models import ItemSupplierLink, ReturnPieceDetail
        from .services.returns import inspect_return_pieces

        first_company = Supplier.objects.create(code=f"CO1-{self.token}", name="Company One")
        second_company = Supplier.objects.create(code=f"CO2-{self.token}", name="Company Two")
        ItemSupplierLink.objects.create(item=self.item, supplier=first_company, is_active=True)
        ItemSupplierLink.objects.create(item=self.item, supplier=second_company, is_active=True)
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item, original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, piece_code=f"26-02-{int(self.token[:6], 16) % 800000 + 100000:06d}",
            original_invoice_line_id=self.invoice_line.pk,
        )
        payload = [{"id": piece.pk, "inspection_status": "accepted", "rejection_reason": ""}]
        with self.assertRaisesMessage(ValidationError, "اختر الشركة المسؤولة عن القطعة"):
            inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=payload)
        piece.supplier = first_company
        piece.save(update_fields=["supplier"])
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=payload)
        piece.refresh_from_db()
        self.assertEqual(piece.supplier_id, first_company.pk)
        self.assertEqual(piece.inspection_status, "accepted")

    def test_external_invoice_groups_use_each_own_invoice_date_for_consumption(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2025, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.bulk_create([
            ItemConsumptionTier(
                rule=rule, month_number=month, value_type="percent",
                value="20.0000" if month == 2 else "10.0000",
            )
            for month in range(1, 13)
        ])
        header = ReturnHeader.objects.create(
            return_no=f"EXT-DATE-{self.token}", return_type="sales",
            customer=self.customer, branch=self.branch, warehouse=self.warehouse,
            request_date=date(2026, 2, 10), original_invoice_date=date(2025, 12, 1),
            external_invoice_no="EXT-DEC", no_invoice_reason="فواتير خارجية متعددة",
        )
        december = ReturnLine.objects.create(
            return_header=header, item=self.item, external_invoice_no="EXT-DEC",
            original_invoice_date=date(2025, 12, 1), requested_quantity="1.000",
            accepted_quantity="1.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        january = ReturnLine.objects.create(
            return_header=header, item=self.item, external_invoice_no="EXT-JAN",
            original_invoice_date=date(2026, 1, 1), requested_quantity="1.000",
            accepted_quantity="1.000", original_unit_price="20.00", original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=december.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=january.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        calculations = {
            row.return_line_id: row for row in calculate_return(
                return_id=header.pk, calculation_date=date(2026, 2, 10)
            )
        }
        self.assertEqual(calculations[december.pk].invoice_date_snapshot, date(2025, 12, 1))
        self.assertEqual(calculations[january.pk].invoice_date_snapshot, date(2026, 1, 1))
        self.assertEqual(calculations[december.pk].consumption_amount, Decimal("4.00"))
        self.assertEqual(calculations[january.pk].consumption_amount, Decimal("2.00"))

    def test_stock_and_returns_report_endpoints(self):
        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        StockMovement.objects.create(
            warehouse=self.warehouse, item=self.item,
            movement_type="purchase_receipt", quantity="5.000",
            direction=1, unit_cost="7.5000", reference_no=f"OPEN-{self.token}",
        )
        StockMovement.objects.create(
            warehouse=self.other_warehouse, item=self.item,
            movement_type="purchase_receipt", quantity="9.000",
            direction=1, unit_cost="7.5000", reference_no=f"OTHER-{self.token}",
        )
        header = self.create_return(
            return_no=f"REPORT-SR-{self.token}", warehouse=self.warehouse,
        )
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="1.000", rejected_quantity="0.000",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"report-post-{self.token}")

        stock = self.client.get(f"/api/stock/?branch_id={self.branch.pk}")
        self.assertEqual(stock.status_code, 200, stock.data)
        self.assertEqual(stock.data[0]["on_hand_quantity"], "6.000")

        movements = self.client.get(f"/api/stock/movements/?branch_id={self.branch.pk}")
        self.assertEqual(movements.status_code, 200, movements.data)
        self.assertGreaterEqual(len(movements.data), 2)
        self.assertTrue(all(row["warehouse_name"] == self.warehouse.name for row in movements.data))

        report = self.client.get(
            f"/api/reports/returns/?date_from=2026-02-01&date_to=2026-02-28&return_type=sales&branch_id={self.branch.pk}"
        )
        self.assertEqual(report.status_code, 200, report.data)
        self.assertEqual(report.data["summary"]["total_returns"], 1)
        self.assertEqual(report.data["summary"]["accepted_quantity"], "1.000")
        self.assertEqual(report.data["summary"]["customer_due"], "18.00")


    def test_admin_posted_return_price_correction_is_idempotent_through_api(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnActionAPIView

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="2.000", rejected_quantity="0.000",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"correction-post-{self.token}")

        admin = MagicMock(is_authenticated=True, is_superuser=True, pk=123)
        payload = {
            "changes": {str(line.pk): {"original_unit_price": "22.00"}},
            "reason": "تصحيح سعر موثق",
            "request_key": f"price-fix-{self.token}",
        }
        factory = APIRequestFactory()
        request = factory.post("/", payload, format="json")
        force_authenticate(request, user=admin)
        first = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="correct")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["status"], "posted")

        request = factory.post("/", payload, format="json")
        force_authenticate(request, user=admin)
        repeated = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="correct")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(
            AuditLog.objects.filter(
                entity_type="return", entity_id=header.pk, action="price_corrected",
            ).count(),
            1,
        )
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=header, transaction_type="adjustment",
            ).count(),
            1,
        )
        line.refresh_from_db()
        self.assertEqual(line.original_unit_price, Decimal("22.00"))
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(calculation.customer_due, Decimal("39.60"))
        # A separate request lowers the price; replay must not duplicate its ledger entry.
        lower_payload = {
            "changes": {str(line.pk): {"original_unit_price": "18.00"}},
            "reason": "تخفيض سعر موثق",
            "request_key": f"price-down-{self.token}",
        }
        for _ in range(2):
            request = factory.post("/", lower_payload, format="json")
            force_authenticate(request, user=admin)
            response = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="correct")
            self.assertEqual(response.status_code, 200, response.data)
        line.refresh_from_db()
        self.assertEqual(line.original_unit_price, Decimal("18.00"))
        calculation.refresh_from_db()
        self.assertEqual(calculation.customer_due, Decimal("32.40"))
        adjustments = CustomerBalanceTransaction.objects.filter(
            return_header=header, transaction_type="adjustment",
        )
        self.assertEqual(adjustments.count(), 2)



    def test_non_superuser_cannot_correct_posted_return_through_api(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnActionAPIView

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        inspect_return_line(
            return_id=header.pk, line_id=line.pk,
            accepted_quantity="2.000", rejected_quantity="0.000",
        )
        calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"permission-post-{self.token}")
        before_audit = AuditLog.objects.filter(entity_type="return", entity_id=header.pk).count()
        before_balance = CustomerBalanceTransaction.objects.filter(return_header=header).count()
        before_stock = StockMovement.objects.filter(return_header=header).count()
        user = MagicMock(is_authenticated=True, is_superuser=False, pk=456)
        request = APIRequestFactory().post("/", {
            "changes": {str(line.pk): {"original_unit_price": "22.00"}},
            "reason": "محاولة تصحيح بدون صلاحية",
            "request_key": f"permission-fix-{self.token}",
        }, format="json")
        force_authenticate(request, user=user)
        response = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="correct")
        self.assertEqual(response.status_code, 403, response.data)
        line.refresh_from_db()
        self.assertEqual(line.original_unit_price, Decimal("20.00"))
        self.assertEqual(AuditLog.objects.filter(entity_type="return", entity_id=header.pk).count(), before_audit)
        self.assertEqual(CustomerBalanceTransaction.objects.filter(return_header=header).count(), before_balance)
        self.assertEqual(StockMovement.objects.filter(return_header=header).count(), before_stock)


    def test_mixed_consumption_price_correction_preserves_piece_amounts(self):
        from .api import _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces
        from .services.return_corrections import correct_posted_return

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="2.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        pieces = [ReturnPieceDetail.objects.create(
            return_line=line, piece_code=_next_piece_code(date(2026, 2, 1)),
            production_date=date(2026, 1, 10) if i == 0 else date(2024, 12, 10),
        ) for i in range(2)]
        inspect_return_pieces(return_id=header.pk, line_id=line.pk, pieces=[
            {"id": piece.pk, "inspection_status": "accepted"} for piece in pieces
        ])
        calculate_return(return_id=header.pk, manual_inputs={
            f"piece:{pieces[0].pk}": {"date_basis": "production"},
            f"piece:{pieces[1].pk}": {"date_basis": "production", "amount": "5.00",
                                    "reason": "تقدير يدوي"},
        }, calculation_date=date(2026, 2, 10))
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"mixed-price-post-{self.token}")
        correct_posted_return(return_id=header.pk, changes={
            line.pk: {"original_unit_price": "30.00"},
        }, reason="تصحيح سعر المرتجع", actor_id=123,
            request_key=f"mixed-price-{self.token}")
        pieces[0].refresh_from_db()
        pieces[1].refresh_from_db()
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(pieces[0].consumption_amount, Decimal("3.00"))
        self.assertEqual(pieces[1].consumption_amount, Decimal("5.00"))
        self.assertEqual(calculation.consumption_amount, Decimal("8.00"))
        self.assertEqual(calculation.customer_due, Decimal("52.00"))
        self.assertEqual(calculation.consumption_type, "mixed")

        # Removing the manual piece must preserve the remaining historical
        # percentage calculation and reverse exactly one unit of stock.
        from .services.return_corrections import correct_posted_return_piece_set
        correct_posted_return_piece_set(
            return_id=header.pk,
            changes={str(line.pk): {"delete_piece_ids": [pieces[1].pk]}},
            reason="حذف القطعة ذات الاستهلاك اليدوي",
            actor_id=123, request_key=f"mixed-delete-{self.token}",
        )
        line.refresh_from_db()
        pieces[0].refresh_from_db()
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(line.accepted_quantity, Decimal("1.000"))
        self.assertEqual(pieces[0].consumption_amount, Decimal("3.00"))
        self.assertEqual(calculation.consumption_amount, Decimal("3.00"))
        self.assertEqual(calculation.customer_due, Decimal("27.00"))
        self.assertFalse(ReturnPieceDetail.objects.filter(pk=pieces[1].pk).exists())
        movement = StockMovement.objects.get(
            idempotency_key=f"correction:{header.pk}:mixed-delete-{self.token}:stock:{line.pk}",
        )
        self.assertEqual(movement.direction, -1)
        self.assertEqual(movement.quantity, Decimal("1.000"))
        self.assertEqual(movement.unit_cost, Decimal("7.5000"))

    def test_admin_production_date_correction_recalculates_historical_consumption(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .api import ReturnActionAPIView, _next_piece_code
        from .models import ReturnPieceDetail
        from .services.returns import inspect_return_pieces

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=2, value_type="percent", value="20.0000",
        )
        header = self.create_return(warehouse=self.warehouse)
        line = ReturnLine.objects.create(
            return_header=header, item=self.item,
            original_invoice_line_id=self.invoice_line.pk,
            requested_quantity="1.000", original_unit_price="20.00",
            original_unit_cost="7.5000",
        )
        piece = ReturnPieceDetail.objects.create(
            return_line=line, piece_code=_next_piece_code(date(2026, 2, 1)),
            production_date=date(2026, 1, 10),
        )
        inspect_return_pieces(
            return_id=header.pk, line_id=line.pk,
            pieces=[{"id": piece.pk, "inspection_status": "accepted"}],
        )
        calculate_return(
            return_id=header.pk,
            manual_inputs={f"piece:{piece.pk}": {"date_basis": "production"}},
            calculation_date=date(2026, 2, 10),
        )
        approve_return(return_id=header.pk)
        post_return(return_id=header.pk, idempotency_key=f"production-post-{self.token}")

        admin = MagicMock(is_authenticated=True, is_superuser=True, pk=123)
        payload = {
            "changes": {
                str(line.pk): {
                    "pieces": [{
                        "id": piece.pk, "status": "accepted", "reason": "",
                        "production_date": "2025-12-10",
                    }],
                },
            },
            "reason": "تصحيح تاريخ الإنتاج",
            "request_key": f"production-date-{self.token}",
        }
        request = APIRequestFactory().post("/", payload, format="json")
        force_authenticate(request, user=admin)
        response = ReturnActionAPIView.as_view()(request, return_id=header.pk, action="correct")
        self.assertEqual(response.status_code, 200, response.data)

        piece.refresh_from_db()
        calculation = ReturnCalculation.objects.get(return_line=line)
        self.assertEqual(piece.production_date, date(2025, 12, 10))
        self.assertEqual(piece.elapsed_months, 2)
        self.assertEqual(piece.consumption_rate_snapshot, Decimal("20.0000"))
        self.assertEqual(piece.consumption_amount, Decimal("4.00"))
        self.assertEqual(calculation.consumption_amount, Decimal("4.00"))
        self.assertEqual(calculation.customer_due, Decimal("16.00"))
        audit = AuditLog.objects.get(
            entity_type="return", entity_id=header.pk, action="price_corrected",
        )
        piece_audit = audit.details["lines"][0]["piece_changes"][0]
        self.assertEqual(piece_audit["old_consumption_amount"], "2.00")
        self.assertEqual(piece_audit["final_consumption_amount"], "4.00")

        manual_payload = {
            "changes": {
                str(line.pk): {
                    "pieces": [{
                        "id": piece.pk, "status": "accepted", "reason": "",
                        "production_date": "2024-12-10",
                        "manual_consumption_amount": "5.00",
                        "manual_reason": "تقدير يدوي موثق بعد مرور أكثر من 12 شهرًا",
                    }],
                },
            },
            "reason": "تعديل تاريخ الإنتاج مع استهلاك يدوي",
            "request_key": f"production-manual-{self.token}",
        }
        request = APIRequestFactory().post("/", manual_payload, format="json")
        force_authenticate(request, user=admin)
        manual_response = ReturnActionAPIView.as_view()(
            request, return_id=header.pk, action="correct",
        )
        self.assertEqual(manual_response.status_code, 200, manual_response.data)
        piece.refresh_from_db()
        calculation.refresh_from_db()
        self.assertEqual(piece.elapsed_months, 14)
        self.assertEqual(piece.consumption_type, "manual")
        self.assertEqual(piece.consumption_rate_snapshot, None)
        self.assertEqual(piece.consumption_amount, Decimal("5.00"))
        self.assertEqual(calculation.customer_due, Decimal("15.00"))
        self.assertEqual(
            CustomerBalanceTransaction.objects.filter(
                return_header=header, transaction_type="adjustment",
            ).count(),
            2,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                entity_type="return", entity_id=header.pk, action="price_corrected",
            ).count(),
            2,
        )

    def test_draft_sales_invoice_can_be_edited_but_posted_invoice_is_locked(self):
        draft = SalesInvoice.objects.create(
            invoice_no=f"SI-EDIT-{self.token}", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 3, 1), status="draft", total_amount="20.00",
        )
        original_line = SalesInvoiceLine.objects.create(
            invoice=draft, item=self.item, quantity="1.000", unit_price="20.00",
        )
        payload = {
            "party_id": self.customer.pk,
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "invoice_date": "2026-03-05",
            "currency_code": "EGP",
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "2.000",
                "unit_price": "15.00",
            }],
        }
        response = self.client.put(
            f"/api/invoice-management/sales/{draft.pk}/",
            payload,
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        draft.refresh_from_db()
        self.assertEqual(draft.invoice_date, date(2026, 3, 5))
        self.assertEqual(draft.total_amount, Decimal("30.00"))
        self.assertEqual(draft.status, "draft")
        edited_line = draft.lines.get()
        self.assertNotEqual(edited_line.pk, original_line.pk)
        self.assertEqual(edited_line.quantity, Decimal("2.000"))
        self.assertEqual(edited_line.unit_price, Decimal("15.00"))
        self.assertFalse(StockMovement.objects.filter(reference_no=draft.invoice_no).exists())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM invoice_party_ledger WHERE sales_invoice_id = %s",
                [draft.pk],
            )
            self.assertEqual(cursor.fetchone()[0], 0)
        self.assertTrue(AuditLog.objects.filter(
            entity_type="sales_invoice", entity_id=draft.pk, action="draft_updated",
        ).exists())

        draft.status = "posted"
        draft.save(update_fields=["status"])
        locked_payload = {
            **payload,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "3.000",
                "unit_price": "99.00",
            }],
        }
        locked = self.client.put(
            f"/api/invoice-management/sales/{draft.pk}/",
            locked_payload,
            format="json",
        )
        self.assertEqual(locked.status_code, 409, locked.data)
        draft.refresh_from_db()
        self.assertEqual(draft.total_amount, Decimal("30.00"))
        self.assertEqual(draft.lines.get().quantity, Decimal("2.000"))


    def test_draft_purchase_invoice_can_be_edited_without_stock_or_supplier_ledger_changes(self):
        supplier = Supplier.objects.create(
            code=f"SUP-EDIT-{self.token}", name="مورد تعديل مسودة",
        )
        draft = PurchaseInvoice.objects.create(
            invoice_no=f"PI-EDIT-{self.token}", supplier=supplier,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 3, 1), status="draft", total_amount="20.00",
        )
        original_line = PurchaseInvoiceLine.objects.create(
            invoice=draft, item=self.item, quantity="1.000", unit_cost="20.00",
        )
        payload = {
            "party_id": supplier.pk,
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "invoice_date": "2026-03-06",
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "3.000",
                "unit_cost": "12.50",
            }],
        }
        response = self.client.put(
            f"/api/invoice-management/purchase/{draft.pk}/",
            payload, format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        draft.refresh_from_db()
        self.assertEqual(draft.invoice_date, date(2026, 3, 6))
        self.assertEqual(draft.total_amount, Decimal("37.50000"))
        edited_line = draft.lines.get()
        self.assertNotEqual(edited_line.pk, original_line.pk)
        self.assertEqual(edited_line.quantity, Decimal("3.000"))
        self.assertEqual(edited_line.unit_cost, Decimal("12.50"))
        self.assertFalse(StockMovement.objects.filter(reference_no=draft.invoice_no).exists())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM invoice_party_ledger WHERE purchase_invoice_id = %s",
                [draft.pk],
            )
            self.assertEqual(cursor.fetchone()[0], 0)


    def test_draft_invoice_edit_rejects_malformed_line_without_partial_changes(self):
        draft = SalesInvoice.objects.create(
            invoice_no=f"SI-BAD-EDIT-{self.token}", customer=self.customer,
            branch=self.branch, warehouse=self.warehouse,
            invoice_date=date(2026, 3, 1), status="draft", total_amount="20.00",
        )
        line = SalesInvoiceLine.objects.create(
            invoice=draft, item=self.item, quantity="1.000", unit_price="20.00",
        )
        response = self.client.put(
            f"/api/invoice-management/sales/{draft.pk}/",
            {
                "party_id": self.customer.pk,
                "branch_id": self.branch.pk,
                "warehouse_id": self.warehouse.pk,
                "invoice_date": "2026-03-08",
                "lines": [None],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        draft.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual(draft.invoice_date, date(2026, 3, 1))
        self.assertEqual(draft.total_amount, Decimal("20.00"))
        self.assertEqual(line.quantity, Decimal("1.000"))
        self.assertEqual(line.unit_price, Decimal("20.00"))


    def test_posted_sales_return_quantity_increase_and_decrease_reconcile_stock_and_credit(self):
        from .services.return_corrections import correct_posted_return

        rule = ItemConsumptionRule.objects.create(
            item=self.item, effective_from=date(2026, 1, 1), is_active=True,
        )
        ItemConsumptionTier.objects.create(
            rule=rule, month_number=1, value_type="percent", value="10.0000",
        )

        cases = (
            # Initial accepted, rejected, corrected accepted, corrected rejected, stock delta.
            ("increase", "1.000", "1.000", "2.000", "0.000", Decimal("1.000")),
            ("decrease", "2.000", "0.000", "1.000", "1.000", Decimal("-1.000")),
        )
        for label, accepted, rejected, new_accepted, new_rejected, expected_stock_delta in cases:
            with self.subTest(direction=label):
                header = self.create_return(
                    return_no=f"CORR-{label}-{self.token}",
                    warehouse=self.warehouse,
                )
                line = ReturnLine.objects.create(
                    return_header=header, item=self.item,
                    original_invoice_line_id=self.invoice_line.pk,
                    requested_quantity="2.000", original_unit_price="20.00",
                    original_unit_cost="7.5000",
                )
                inspect_return_line(
                    return_id=header.pk, line_id=line.pk,
                    accepted_quantity=accepted, rejected_quantity=rejected,
                    rejection_reason="فحص غير مطابق" if Decimal(rejected) else "",
                )
                calculate_return(return_id=header.pk, calculation_date=date(2026, 2, 10))
                approve_return(return_id=header.pk)
                post_return(return_id=header.pk, idempotency_key=f"quantity-post-{label}-{self.token}")

                before_stock = sum(
                    (row.quantity * row.direction for row in StockMovement.objects.filter(
                        warehouse=self.warehouse, item=self.item
                    )), Decimal("0"),
                )
                before_credit = sum(
                    (row.amount * row.direction for row in CustomerBalanceTransaction.objects.filter(
                        return_header=header
                    )), Decimal("0"),
                )
                correct_posted_return(
                    return_id=header.pk,
                    changes={line.pk: {
                        "accepted_quantity": new_accepted,
                        "rejected_quantity": new_rejected,
                        **({"rejection_reason": "فحص غير مطابق"} if Decimal(new_rejected) else {}),
                    }},
                    reason=f"اختبار تصحيح الكمية {label}",
                    actor_id=123,
                    request_key=f"quantity-correction-{label}-{self.token}",
                )

                line.refresh_from_db()
                self.assertEqual(line.accepted_quantity, Decimal(new_accepted))
                self.assertEqual(line.rejected_quantity, Decimal(new_rejected))
                after_stock = sum(
                    (row.quantity * row.direction for row in StockMovement.objects.filter(
                        warehouse=self.warehouse, item=self.item
                    )), Decimal("0"),
                )
                self.assertEqual(after_stock - before_stock, expected_stock_delta)
                after_credit = sum(
                    (row.amount * row.direction for row in CustomerBalanceTransaction.objects.filter(
                        return_header=header
                    )), Decimal("0"),
                )
                self.assertEqual(after_credit - before_credit,
                                 (Decimal(new_accepted) - Decimal(accepted)) * Decimal("18.00"))
                self.assertEqual(AuditLog.objects.filter(
                    entity_type="return", entity_id=header.pk, action="price_corrected",
                    details__request_key=f"quantity-correction-{label}-{self.token}",
                ).count(), 1)


class PostedReturnCorrectionArithmeticTests(SimpleTestCase):
    """Guard the stock arithmetic used by posted-return compensating entries."""

    def test_sales_return_quantity_increase_adds_stock(self):
        from .services.return_corrections import corrected_stock_delta

        delta, balance = corrected_stock_delta(
            return_type="sales", old_quantity=Decimal("2.000"),
            new_quantity=Decimal("3.000"), current_stock=Decimal("5.000"),
        )
        self.assertEqual(delta, Decimal("1.000"))
        self.assertEqual(balance, Decimal("6.000"))

    def test_purchase_return_quantity_increase_consumes_stock(self):
        from .services.return_corrections import corrected_stock_delta

        delta, balance = corrected_stock_delta(
            return_type="purchase", old_quantity=Decimal("2.000"),
            new_quantity=Decimal("3.000"), current_stock=Decimal("5.000"),
        )
        self.assertEqual(delta, Decimal("-1.000"))
        self.assertEqual(balance, Decimal("4.000"))

    def test_correction_rejects_negative_resulting_stock(self):
        from .services.return_corrections import corrected_stock_delta

        with self.assertRaises(ValidationError):
            corrected_stock_delta(
                return_type="purchase", old_quantity=Decimal("1.000"),
                new_quantity=Decimal("3.000"), current_stock=Decimal("1.000"),
            )

    def test_stock_corrections_process_receipts_before_issues(self):
        from .services.return_corrections import order_stock_corrections

        snapshots = [
            {"line_id": 1, "old_quantity": "2.000", "new_quantity": "1.000"},
            {"line_id": 2, "old_quantity": "1.000", "new_quantity": "3.000"},
        ]
        ordered = order_stock_corrections(snapshots, "purchase")
        self.assertEqual([row["line_id"] for row in ordered], [1, 2])


class InitialCompanySetupTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        response = self.client.get("/api/auth/csrf/")
        self.assertEqual(response.status_code, 200)
        self.csrf_token = self.client.cookies["csrftoken"].value
        self.payload = {
            "company_name": "AHT RMS Setup Test",
            "first_name": "Test Admin",
            "username": "aht_setup_test_admin",
            "phone": "01000000000",
            "tax_number": "",
            "address": "Test Address",
            "password": "Xy!8qR#2",
            "password_confirm": "Xy!8qR#2",
        }

    def test_initial_setup_creates_company_and_admin_with_eight_character_password(self):
        response = self.client.post(
            "/api/auth/initial-setup/",
            data=__import__("json").dumps(self.payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )
        self.assertEqual(response.status_code, 201, response.content.decode())
        self.assertTrue(response.json()["authenticated"])
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.get(username="aht_setup_test_admin")
        self.assertTrue(user.check_password("Xy!8qR#2"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT company_name FROM company_profile WHERE id = 1")
            self.assertEqual(cursor.fetchone()[0], "AHT RMS Setup Test")

    def test_initial_setup_rejects_seven_character_password_without_creating_admin(self):
        from django.contrib.auth import get_user_model
        self.payload["password"] = "Xy!8qR#"
        self.payload["password_confirm"] = "Xy!8qR#"
        response = self.client.post(
            "/api/auth/initial-setup/",
            data=__import__("json").dumps(self.payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("8", response.json()["error"])
        self.assertFalse(get_user_model().objects.filter(username="aht_setup_test_admin").exists())
