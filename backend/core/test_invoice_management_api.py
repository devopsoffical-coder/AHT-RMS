from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import DatabaseError, IntegrityError, connection, transaction
from rest_framework.test import APITestCase

from .models import Branch, Customer, Item, Unit, Warehouse, Supplier, StockMovement, SalesInvoice, SalesInvoiceLine, PurchaseInvoice, PurchaseInvoiceLine, ReturnHeader


class InvoiceManagementApiTests(APITestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username=f"invoice-api-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        role = Group.objects.create(name=f"invoice-test-role-{uuid4().hex[:8]}")
        role.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        user.groups.add(role)
        self.client.force_authenticate(user=user)
        cash_account = self.client.post("/api/financial-accounts/", {
            "name": "خزينة اختبار", "account_type": "cash",
            "currency_code": "EGP", "opening_balance": "0.00",
        }, format="json")
        self.assertEqual(cash_account.status_code, 201, cash_account.data)
        self.cash_account_id = cash_account.data["id"]
        bank_account = self.client.post("/api/financial-accounts/", {
            "name": "بنك اختبار", "account_type": "bank",
            "currency_code": "EGP", "opening_balance": "0.00",
        }, format="json")
        self.assertEqual(bank_account.status_code, 201, bank_account.data)
        self.bank_account_id = bank_account.data["id"]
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

    def test_return_only_role_cannot_access_invoice_exchanges(self):
        user = get_user_model().objects.create_user(
            username=f"return-only-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        role = Group.objects.create(name=f"return-only-role-{uuid4().hex[:8]}")
        role.permissions.set(Permission.objects.filter(
            content_type__app_label="core",
            codename__in=["view_returnheader", "change_returnheader"],
        ))
        user.groups.add(role)
        self.client.force_authenticate(user=user)
        for invoice_type in ("sales", "purchase"):
            with self.subTest(invoice_type=invoice_type):
                response = self.client.get("/api/invoice-exchanges/", {"invoice_type": invoice_type})
                self.assertEqual(response.status_code, 403)
                response = self.client.post("/api/invoice-exchanges/", {
                    "invoice_type": invoice_type,
                }, format="json")
                self.assertEqual(response.status_code, 403)

    def test_invoice_exchange_report_requires_sales_and_purchase_view_permissions(self):
        report_url = "/api/reports/returns/detailed/?mode=invoice-exchange"

        return_user = get_user_model().objects.create_user(
            username=f"report-return-only-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        return_role = Group.objects.create(name=f"report-return-role-{uuid4().hex[:8]}")
        return_role.permissions.set(Permission.objects.filter(
            content_type__app_label="core",
            codename__in=["view_returnheader", "change_returnheader"],
        ))
        return_user.groups.add(return_role)
        self.client.force_authenticate(user=return_user)
        self.assertEqual(self.client.get(report_url).status_code, 403)

        sales_user = get_user_model().objects.create_user(
            username=f"report-sales-only-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        sales_role = Group.objects.create(name=f"report-sales-role-{uuid4().hex[:8]}")
        sales_role.permissions.set(Permission.objects.filter(
            content_type__app_label="core",
            codename="view_salesinvoice",
        ))
        sales_user.groups.add(sales_role)
        self.client.force_authenticate(user=sales_user)
        self.assertEqual(self.client.get(report_url).status_code, 403)

        both_user = get_user_model().objects.create_user(
            username=f"report-both-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        both_role = Group.objects.create(name=f"report-both-role-{uuid4().hex[:8]}")
        both_role.permissions.set(Permission.objects.filter(
            content_type__app_label="core",
            codename__in=["view_salesinvoice", "view_purchaseinvoice"],
        ))
        both_user.groups.add(both_role)
        self.client.force_authenticate(user=both_user)
        response = self.client.get(report_url)
        self.assertEqual(response.status_code, 200, response.data)

    def test_sales_exchange_permission_does_not_grant_purchase_exchange_access(self):
        sale = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "1", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        user = get_user_model().objects.create_user(
            username=f"sales-only-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        role = Group.objects.create(name=f"sales-only-role-{uuid4().hex[:8]}")
        role.permissions.set(Permission.objects.filter(
            content_type__app_label="core",
            codename__in=["view_salesinvoice", "change_salesinvoice"],
        ))
        user.groups.add(role)
        self.client.force_authenticate(user=user)
        self.assertEqual(
            self.client.get("/api/invoice-exchanges/", {"invoice_type": "sales", "invoice_id": sale.data["id"]}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/invoice-exchanges/", {"invoice_type": "purchase", "invoice_id": sale.data["id"]}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/invoice-exchanges/", {"invoice_type": "purchase"}, format="json").status_code,
            403,
        )

    def test_invoice_drafts_reject_quantity_and_price_precision_beyond_database_columns(self):
        base = {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
        }
        for line in (
            {"item_id": self.item.pk, "quantity": "1.0005", "unit_price": "10.00"},
            {"item_id": self.item.pk, "quantity": "3.000", "unit_price": "1.005"},
        ):
            with self.subTest(line=line):
                response = self.client.post(
                    "/api/invoice-management/",
                    {**base, "lines": [line]},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(SalesInvoice.objects.count(), 0)

        created = self.client.post("/api/invoice-management/", {
            **base,
            "lines": [{"item_id": self.item.pk, "quantity": "3.000", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        invoice = SalesInvoice.objects.get(pk=created.data["id"])

        edited = self.client.put(
            f"/api/invoice-management/sales/{invoice.pk}/",
            {
                "invoice_date": "2026-12-21",
                "branch_id": self.branch.pk,
                "warehouse_id": self.warehouse.pk,
                "party_id": self.customer.pk,
                "currency_code": "EGP",
                "lines": [{"item_id": self.item.pk, "quantity": "3.000", "unit_price": "1.005"}],
            },
            format="json",
        )
        self.assertEqual(edited.status_code, 400, edited.data)
        invoice.refresh_from_db()
        line = SalesInvoiceLine.objects.get(invoice=invoice)
        self.assertEqual(invoice.total_amount, Decimal("30.00"))
        self.assertEqual(line.quantity, Decimal("3.000"))
        self.assertEqual(line.unit_price, Decimal("10.00"))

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

    def _create_purchase_invoice(self, quantity="10", unit_cost="4.50"):
        supplier = Supplier.objects.create(
            code=f"S-{uuid4().hex[:8]}", name="مورد اختبار",
            phone="", address="", is_active=True,
        )
        return self.client.post("/api/invoice-management/", {
            "invoice_type": "purchase",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "supplier_id": supplier.pk,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": quantity,
                "unit_cost": unit_cost,
            }],
        }, format="json")

    def test_purchase_posting_receives_stock_and_is_idempotent(self):
        created = self._create_purchase_invoice()
        self.assertEqual(created.status_code, 201, created.data)
        url = f"/api/invoice-management/purchase/{created.data['id']}/post/"
        payload = {"idempotency_key": "purchase-test-post-001"}
        posted = self.client.post(url, payload, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(posted.data["status"], "posted")
        movements = StockMovement.objects.filter(reference_no=created.data["invoice_no"])
        self.assertEqual(movements.count(), 1)
        self.assertEqual(movements.first().direction, 1)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT party_type, credit, reference_no FROM invoice_party_ledger WHERE purchase_invoice_id = %s",
                [created.data["id"]],
            )
            ledger_row = cursor.fetchone()
        self.assertEqual(ledger_row[0], "supplier")
        self.assertEqual(str(ledger_row[1]), str(created.data["total_amount"]))
        self.assertEqual(ledger_row[2], created.data["invoice_no"])
        balances = self.client.get("/api/party-balances/?type=suppliers")
        self.assertEqual(balances.status_code, 200, balances.data)
        self.assertTrue(any(row["supplier_name"] == "مورد اختبار" and row["balance_due"] == str(ledger_row[1]) for row in balances.data))
        repeated = self.client.post(url, payload, format="json")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(movements.count(), 1)

    def test_sales_posting_uses_average_cost_and_rejects_negative_stock(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        purchase_post = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "purchase-for-sale-001"}, format="json",
        )
        self.assertEqual(purchase_post.status_code, 200, purchase_post.data)

        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "2",
                "unit_price": "10.00",
            }],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        posted = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "sales-post-test-001"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        line = SalesInvoiceLine.objects.get(invoice_id=sales.data["id"])
        self.assertEqual(str(line.original_unit_cost), "4.5000")
        movement = StockMovement.objects.get(reference_no=sales.data["invoice_no"])
        self.assertEqual(movement.direction, -1)
        self.assertEqual(str(movement.unit_cost), "4.5000")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT party_type, debit, reference_no FROM invoice_party_ledger WHERE sales_invoice_id = %s",
                [sales.data["id"]],
            )
            ledger_row = cursor.fetchone()
        self.assertEqual(ledger_row[0], "customer")
        self.assertEqual(str(ledger_row[1]), str(sales.data["total_amount"]))
        self.assertEqual(ledger_row[2], sales.data["invoice_no"])
        balances = self.client.get("/api/party-balances/?type=customers&party_id=" + str(self.customer.pk))
        self.assertEqual(balances.status_code, 200, balances.data)
        self.assertEqual(len(balances.data), 1)
        self.assertEqual(balances.data[0]["balance_due"], str(ledger_row[1]))
        statement = self.client.get(
            "/api/party-ledger/?type=customers&party_id=" + str(self.customer.pk)
        )
        self.assertEqual(statement.status_code, 200, statement.data)
        self.assertTrue(any(row["invoice_no"] == sales.data["invoice_no"] for row in statement.data))

        shortage = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{
                "item_id": self.item.pk,
                "quantity": "99",
                "unit_price": "10.00",
            }],
        }, format="json")
        self.assertEqual(shortage.status_code, 201, shortage.data)
        failed = self.client.post(
            f"/api/invoice-management/sales/{shortage.data['id']}/post/",
            {"idempotency_key": "sales-shortage-test-001"}, format="json",
        )
        self.assertEqual(failed.status_code, 400, failed.data)
        self.assertEqual(failed.data["error"].find("الرصيد غير كافٍ") >= 0, True)

    def test_party_ledger_accepts_standalone_receipt_and_supplier_payment(self):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type, customer_id, transaction_type, debit, credit,
                   reference_no, idempotency_key)
                VALUES ('customer', %s, 'receipt', 0, 25.00, 'RCPT-TEST-1',
                        %s)
                RETURNING id
                """,
                [self.customer.pk, f"test-receipt:{uuid4().hex}"],
            )
            receipt_id = cursor.fetchone()[0]

            supplier = Supplier.objects.create(
                code=f"SP-{uuid4().hex[:8]}", name="مورد تسوية اختبار",
                phone="", address="", is_active=True,
            )
            cursor.execute(
                """
                INSERT INTO invoice_party_ledger
                  (party_type, supplier_id, transaction_type, debit, credit,
                   reference_no, idempotency_key)
                VALUES ('supplier', %s, 'payment', 30.00, 0, 'PAY-TEST-1',
                        %s)
                RETURNING id
                """,
                [supplier.pk, f"test-payment:{uuid4().hex}"],
            )
            payment_id = cursor.fetchone()[0]

        self.assertIsNotNone(receipt_id)
        self.assertIsNotNone(payment_id)

    def test_party_ledger_rejects_invoice_transaction_without_invoice_link(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                    """
                    INSERT INTO invoice_party_ledger
                      (party_type, customer_id, transaction_type, debit, credit,
                       reference_no, idempotency_key)
                    VALUES ('customer', %s, 'sales_invoice', 10.00, 0,
                            'INVALID-TEST', %s)
                    """,
                    [self.customer.pk, f"invalid-invoice:{uuid4().hex}"],
                )

    def test_customer_receipt_allocates_partially_and_is_idempotent(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted_purchase = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "receipt-stock-purchase"}, format="json",
        )
        self.assertEqual(posted_purchase.status_code, 200, posted_purchase.data)

        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        posted_sales = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "receipt-customer-sale"}, format="json",
        )
        self.assertEqual(posted_sales.status_code, 200, posted_sales.data)

        second_sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "1", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(second_sales.status_code, 201, second_sales.data)
        second_posted = self.client.post(
            f"/api/invoice-management/sales/{second_sales.data['id']}/post/",
            {"idempotency_key": "receipt-customer-sale-2"}, format="json",
        )
        self.assertEqual(second_posted.status_code, 200, second_posted.data)

        payload = {
            "party_type": "customers", "party_id": self.customer.pk,
            "financial_account_id": self.cash_account_id, "amount": "25.00", "settlement_date": "2026-12-21",
            "payment_method": "cash", "idempotency_key": "customer-receipt-test-001",
            "allocations": [
                {"invoice_id": sales.data["id"], "amount": "10.00"},
                {"invoice_id": second_sales.data["id"], "amount": "5.00"},
            ],
        }
        receipt = self.client.post("/api/party-settlements/", payload, format="json")
        self.assertEqual(receipt.status_code, 201, receipt.data)
        self.assertEqual(receipt.data["allocated_amount"], "15.00")
        self.assertEqual(receipt.data["unallocated_amount"], "10.00")
        account_rows_before_reverse = self.client.get("/api/financial-accounts/")
        cash_before_reverse = next(row for row in account_rows_before_reverse.data if row["id"] == self.cash_account_id)
        self.assertEqual(cash_before_reverse["balance"], "25.00")

        repeated = self.client.post("/api/party-settlements/", payload, format="json")
        self.assertEqual(repeated.status_code, 200, repeated.data)
        self.assertEqual(repeated.data["voucher_no"], receipt.data["voucher_no"])

        open_items = self.client.get(
            f"/api/party-open-invoices/?type=customers&party_id={self.customer.pk}"
        )
        self.assertEqual(open_items.status_code, 200, open_items.data)
        invoice = next(row for row in open_items.data if row["invoice_id"] == sales.data["id"])
        self.assertEqual(invoice["outstanding"], "10.00")
        second_open = next(row for row in open_items.data if row["invoice_id"] == second_sales.data["id"])
        self.assertEqual(second_open["outstanding"], "15.00")

        overpay = dict(payload)
        overpay["idempotency_key"] = "customer-receipt-over-allocation"
        overpay["amount"] = "30.00"
        overpay["allocations"] = [{"invoice_id": sales.data["id"], "amount": "11.00"}]
        rejected = self.client.post("/api/party-settlements/", overpay, format="json")
        self.assertEqual(rejected.status_code, 400)

        reversed_receipt = self.client.post(
            f"/api/party-settlements/{receipt.data['id']}/reverse/", {}, format="json"
        )
        self.assertEqual(reversed_receipt.status_code, 200, reversed_receipt.data)
        self.assertEqual(reversed_receipt.data["status"], "reversed")
        repeated_reverse = self.client.post(
            f"/api/party-settlements/{receipt.data['id']}/reverse/", {}, format="json"
        )
        self.assertEqual(repeated_reverse.status_code, 200, repeated_reverse.data)
        reopened = self.client.get(
            f"/api/party-open-invoices/?type=customers&party_id={self.customer.pk}"
        )
        self.assertTrue(all(row["outstanding"] == "20.00" for row in reopened.data))
        customer_balance = self.client.get(
            f"/api/party-balances/?type=customers&party_id={self.customer.pk}"
        )
        self.assertEqual(customer_balance.data[0]["balance_due"], "40.00")
        account_rows = self.client.get("/api/financial-accounts/")
        cash_row = next(row for row in account_rows.data if row["id"] == self.cash_account_id)
        self.assertEqual(cash_row["balance"], "0.00")
        receipt_history = self.client.get("/api/party-settlements/?type=customers")
        self.assertEqual(receipt_history.data[0]["status"], "reversed")

    def test_supplier_payment_reduces_payable_and_allocates_purchase_invoice(self):
        purchase = self._create_purchase_invoice(quantity="4", unit_cost="12.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "supplier-payment-purchase"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)

        supplier_id = PurchaseInvoice.objects.get(pk=purchase.data["id"]).supplier_id
        supplier = Supplier.objects.get(pk=supplier_id)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_account_transactions
                  (account_id, settlement_id, transaction_type, direction, amount, reference_no, idempotency_key)
                VALUES (%s, NULL, 'adjustment', 1, 50.00, %s, %s)
                """,
                [self.bank_account_id, "INITIAL-BANK-FUNDING", "supplier-payment-bank-funding"],
            )
        payment = self.client.post("/api/party-settlements/", {
            "party_type": "suppliers", "party_id": supplier.pk,
            "financial_account_id": self.bank_account_id, "amount": "20.00", "settlement_date": "2026-12-21",
            "payment_method": "bank_transfer", "idempotency_key": "supplier-payment-test-001",
            "allocations": [{"invoice_id": purchase.data["id"], "amount": "10.00"}],
        }, format="json")
        self.assertEqual(payment.status_code, 201, payment.data)
        self.assertEqual(payment.data["unallocated_amount"], "10.00")
        account_rows_before_reverse = self.client.get("/api/financial-accounts/")
        bank_before_reverse = next(row for row in account_rows_before_reverse.data if row["id"] == self.bank_account_id)
        self.assertEqual(bank_before_reverse["balance"], "30.00")

        open_items = self.client.get(
            f"/api/party-open-invoices/?type=suppliers&party_id={supplier.pk}"
        )
        self.assertEqual(open_items.status_code, 200, open_items.data)
        invoice = next(row for row in open_items.data if row["invoice_id"] == purchase.data["id"])
        self.assertEqual(invoice["outstanding"], "40.00")

        reversed_payment = self.client.post(
            f"/api/party-settlements/{payment.data['id']}/reverse/", {}, format="json"
        )
        self.assertEqual(reversed_payment.status_code, 200, reversed_payment.data)
        reopened = self.client.get(
            f"/api/party-open-invoices/?type=suppliers&party_id={supplier.pk}"
        )
        self.assertEqual(reopened.data[0]["outstanding"], "50.00")
        supplier_balance = self.client.get(
            f"/api/party-balances/?type=suppliers&party_id={supplier.pk}"
        )
        self.assertEqual(supplier_balance.data[0]["balance_due"], "50.00")
        account_rows = self.client.get("/api/financial-accounts/")
        bank_row = next(row for row in account_rows.data if row["id"] == self.bank_account_id)
        self.assertEqual(bank_row["balance"], "50.00")

    def test_financial_account_opening_balance_is_included_in_balance_view(self):
        created = self.client.post("/api/financial-accounts/", {
            "name": "حساب افتتاحي", "account_type": "bank",
            "currency_code": "EGP", "opening_balance": "125.50",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        accounts = self.client.get("/api/financial-accounts/")
        account = next(row for row in accounts.data if row["id"] == created.data["id"])
        self.assertEqual(account["balance"], "125.50")

    def test_sales_invoice_rejects_empty_lines(self):
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "customer_id": self.customer.pk,
            "lines": [],
        }, format="json")
        self.assertEqual(response.status_code, 400)


    def test_sales_return_can_combine_two_invoices_for_same_customer(self):
        from .models import SalesInvoice

        sources = []
        for index in (1, 2):
            invoice = SalesInvoice.objects.create(
                invoice_no=f"SI-MULTI-{uuid4().hex[:8]}",
                customer=self.customer, branch=self.branch,
                invoice_date=f"2026-12-0{index}", status="posted",
                total_amount="20.00",
            )
            line = SalesInvoiceLine.objects.create(
                invoice=invoice, item=self.item, quantity="1.000",
                unit_price="20.00", original_unit_cost="6.2500",
            )
            sources.append((invoice, line))
        response = self.client.post("/api/returns/", {
            "return_type": "sales",
            "request_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "invoice_ids": [invoice.pk for invoice, _ in sources],
            "lines": [{
                "source_line_id": line.pk,
                "requested_quantity": "1",
                "pieces": [{}],
            } for _, line in sources],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            {line["source_line_id"] for line in response.data["lines"]},
            {line.pk for _, line in sources},
        )

    def test_manual_sales_return_can_be_created_without_system_invoice(self):
        response = self.client.post("/api/returns/", {
            "return_type": "sales",
            "request_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "original_invoice_date": "2026-06-01",
            "external_invoice_no": "OLD-SALE-77",
            "no_invoice_reason": "فاتورة صادرة من النظام السابق وغير مدخلة هنا",
            "lines": [{
                "item_id": self.item.pk,
                "requested_quantity": "2",
                "pieces": [{}, {}],
                "unit_price": "15.00",
                "unit_cost": "6.2500",
            }],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["original_invoice_no"], "OLD-SALE-77")
        self.assertEqual(response.data["original_invoice_date"], "2026-06-01")
        self.assertEqual(response.data["no_invoice_reason"], "فاتورة صادرة من النظام السابق وغير مدخلة هنا")
        self.assertEqual(response.data["lines"][0]["source_line_id"], None)
        self.assertEqual(response.data["lines"][0]["original_unit_price"], "15.00")
        self.assertEqual(response.data["lines"][0]["original_unit_cost"], "6.2500")

    def test_external_sales_return_accepts_same_item_from_two_invoice_dates(self):
        response = self.client.post("/api/returns/", {
            "return_type": "sales",
            "request_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "no_invoice_reason": "فواتير خارجية",
            "lines": [
                {"item_id": self.item.pk, "requested_quantity": "1", "unit_price": "15.00", "unit_cost": "6.25", "external_invoice_no": "OLD-1", "original_invoice_date": "2026-06-01", "pieces": [{}]},
                {"item_id": self.item.pk, "requested_quantity": "1", "unit_price": "16.00", "unit_cost": "6.25", "external_invoice_no": "OLD-2", "original_invoice_date": "2026-07-01", "pieces": [{}]},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        from core.models import ReturnLine
        lines = list(ReturnLine.objects.filter(return_header_id=response.data["id"]).order_by("id"))
        self.assertEqual([line.external_invoice_no for line in lines], ["OLD-1", "OLD-2"])
        self.assertEqual([str(line.original_invoice_date) for line in lines], ["2026-06-01", "2026-07-01"])
        header = ReturnHeader.objects.get(pk=response.data["id"])
        self.assertEqual(header.external_invoice_no, "OLD-1")
        self.assertEqual(header.original_invoice_date, date(2026, 6, 1))

    def test_manual_purchase_return_rejects_stock_without_customer_return_source(self):
        supplier = Supplier.objects.create(
            code=f"SUP-MAN-{uuid4().hex[:8]}", name="مورد مرتجع يدوي",
            phone="", address="", is_active=True,
        )
        response = self.client.post("/api/returns/", {
            "return_type": "purchase",
            "request_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "supplier_id": supplier.pk,
            "original_invoice_date": "2026-05-15",
            "no_invoice_reason": "مستند المورد غير متوفر",
            "lines": [{
                "item_id": self.item.pk,
                "requested_quantity": "1.5",
                "unit_price": "8.75",
            }],
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("مرتجع العميل", response.data["error"])



    def test_invoice_creation_rejects_malformed_line_payload(self):
        supplier = Supplier.objects.create(
            code=f"SUP-BAD-{uuid4().hex[:8]}", name="مورد اختبار البيانات",
            phone="", address="", is_active=True,
        )
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "purchase",
            "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk,
            "warehouse_id": self.warehouse.pk,
            "supplier_id": supplier.pk,
            "lines": [None],
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(PurchaseInvoice.objects.filter(supplier=supplier).exists())

    def test_party_settlement_rejects_boolean_and_fractional_identifiers_without_side_effects(self):
        supplier = Supplier.objects.create(
            code=f"SP-ID-{uuid4().hex[:8]}", name="مورد اختبار المعرفات",
            phone="", address="", is_active=True,
        )
        base_payload = {
            "party_type": "customers", "party_id": self.customer.pk,
            "financial_account_id": self.cash_account_id, "amount": "5.00",
            "settlement_date": "2026-12-21", "payment_method": "cash",
            "idempotency_key": "invalid-party-settlement-identifiers",
            "allocations": [],
        }
        invalid_payloads = []
        for invalid_party_id in (True, 1.5):
            payload = dict(base_payload)
            payload["party_id"] = invalid_party_id
            invalid_payloads.append(payload)
        payload = dict(base_payload)
        payload["party_id"] = supplier.pk
        payload["financial_account_id"] = 1.5
        invalid_payloads.append(payload)
        payload = dict(base_payload)
        payload["allocations"] = [{"invoice_id": 1.5, "amount": "1.00"}]
        invalid_payloads.append(payload)
        payload = dict(base_payload)
        payload["allocations"] = [{"invoice_id": True, "amount": "1.00"}]
        invalid_payloads.append(payload)

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM party_settlements")
            settlements_before = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM financial_account_transactions")
            movements_before = cursor.fetchone()[0]

        for index, payload in enumerate(invalid_payloads):
            payload["idempotency_key"] = f"invalid-party-settlement-identifiers-{index}"
            response = self.client.post("/api/party-settlements/", payload, format="json")
            self.assertEqual(response.status_code, 400, response.data)

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM party_settlements")
            settlements_after = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM financial_account_transactions")
            movements_after = cursor.fetchone()[0]
        self.assertEqual(settlements_after, settlements_before)
        self.assertEqual(movements_after, movements_before)

    def _stock_quantity(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COALESCE(SUM(quantity * direction),0) FROM stock_movements WHERE item_id=%s AND warehouse_id=%s",
                [self.item.pk, self.warehouse.pk],
            )
            return Decimal(cursor.fetchone()[0])

    def _party_ledger_balance(self, party_type, party_id):
        column = "customer_id" if party_type == "customer" else "supplier_id"
        expression = "debit-credit" if party_type == "customer" else "credit-debit"
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COALESCE(SUM({expression}),0) FROM invoice_party_ledger WHERE {column}=%s",
                [party_id],
            )
            return Decimal(cursor.fetchone()[0])

    def test_sales_invoice_exchange_receives_goods_and_cash_atomically_and_reverses(self):
        purchase = self._create_purchase_invoice(quantity="10", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted_purchase = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "exchange-stock-source-001"}, format="json",
        )
        self.assertEqual(posted_purchase.status_code, 200, posted_purchase.data)

        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        posted_sales = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "exchange-sales-post-001"}, format="json",
        )
        self.assertEqual(posted_sales.status_code, 200, posted_sales.data)

        stock_before = self._stock_quantity()
        payload = {
            "invoice_type": "sales", "invoice_id": sales.data["id"],
            "cash_amount": "10.00", "financial_account_id": self.cash_account_id,
            "payment_method": "cash", "idempotency_key": "sales-exchange-mixed-001",
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "1", "unit_value": "5.005",
            }],
        }
        exchanged = self.client.post("/api/invoice-exchanges/", payload, format="json")
        self.assertEqual(exchanged.status_code, 201, exchanged.data)
        self.assertEqual(exchanged.data["cash_amount"], "10.00")
        self.assertEqual(exchanged.data["goods_amount"], "5.01")
        self.assertEqual(exchanged.data["total_amount"], "15.01")
        self.assertEqual(self._stock_quantity(), stock_before + Decimal("1"))
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), Decimal("24.99"))
        open_invoices = self.client.get(
            f"/api/party-open-invoices/?type=customers&party_id={self.customer.pk}"
        )
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        self.assertEqual(open_invoices.data[0]["outstanding"], "24.99")
        exchange_report = self.client.get(
            f"/api/reports/returns/detailed/?mode=invoice-exchange&date_from=2026-12-01&date_to=2026-12-31&branch_id={self.branch.pk}"
        )
        self.assertEqual(exchange_report.status_code, 200, exchange_report.data)
        self.assertEqual(len(exchange_report.data["rows"]), 1)
        self.assertEqual(exchange_report.data["rows"][0][0], exchanged.data["voucher_no"])
        self.assertEqual(exchange_report.data["rows"][0][3], sales.data["invoice_no"])
        self.assertEqual(exchange_report.data["rows"][0][7:9], ["10.00", "5.01"])
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [self.cash_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("10.00"))

        retry = self.client.post("/api/invoice-exchanges/", payload, format="json")
        self.assertEqual(retry.status_code, 201, retry.data)
        self.assertEqual(retry.data["id"], exchanged.data["id"])
        self.assertEqual(self._stock_quantity(), stock_before + Decimal("1"))
        changed = dict(payload)
        changed["cash_amount"] = "9.00"
        self.assertEqual(self.client.post("/api/invoice-exchanges/", changed, format="json").status_code, 400)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE invoice_exchange_settlements SET total_amount=total_amount+1 WHERE id=%s",
                        [exchanged.data["id"]],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM invoice_exchange_goods_lines WHERE settlement_id=%s",
                        [exchanged.data["id"]],
                    )
        reversed_result = self.client.post(
            f"/api/invoice-exchanges/{exchanged.data['id']}/reverse/", {}, format="json",
        )
        self.assertEqual(reversed_result.status_code, 200, reversed_result.data)
        self.assertEqual(reversed_result.data["status"], "reversed")
        reversed_report = self.client.get(
            f"/api/reports/returns/detailed/?mode=invoice-exchange&date_from=2026-12-01&date_to=2026-12-31&branch_id={self.branch.pk}"
        )
        self.assertEqual(reversed_report.status_code, 200, reversed_report.data)
        self.assertEqual(reversed_report.data["rows"][0][9], "معكوسة")
        self.assertEqual(self._stock_quantity(), stock_before)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), Decimal("40.00"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [self.cash_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("0.00"))
        reversal_retry = self.client.post(
            f"/api/invoice-exchanges/{exchanged.data['id']}/reverse/", {}, format="json",
        )
        self.assertEqual(reversal_retry.status_code, 200, reversal_retry.data)
        self.assertEqual(reversal_retry.data["status"], "reversed")
        self.assertEqual(self._stock_quantity(), stock_before)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), Decimal("40.00"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [self.cash_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("0.00"))

    def test_sales_invoice_exchange_reversal_is_blocked_after_received_goods_are_sold(self):
        purchase = self._create_purchase_invoice(quantity="2", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted_purchase = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "exchange-reversal-stock-source-001"}, format="json",
        )
        self.assertEqual(posted_purchase.status_code, 200, posted_purchase.data)

        def post_sale(key, quantity="1"):
            sale = self.client.post("/api/invoice-management/", {
                "invoice_type": "sales", "invoice_date": "2026-12-21",
                "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
                "customer_id": self.customer.pk,
                "lines": [{"item_id": self.item.pk, "quantity": quantity, "unit_price": "20.00"}],
            }, format="json")
            self.assertEqual(sale.status_code, 201, sale.data)
            posted = self.client.post(
                f"/api/invoice-management/sales/{sale.data['id']}/post/",
                {"idempotency_key": key}, format="json",
            )
            self.assertEqual(posted.status_code, 200, posted.data)
            return sale

        original_sale = post_sale("exchange-reversal-original-sale-001")
        exchanged = self.client.post("/api/invoice-exchanges/", {
            "invoice_type": "sales", "invoice_id": original_sale.data["id"],
            "cash_amount": "0", "idempotency_key": "exchange-reversal-stock-only-001",
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "1", "unit_value": "5.00",
            }],
        }, format="json")
        self.assertEqual(exchanged.status_code, 201, exchanged.data)
        self.assertEqual(self._stock_quantity(), Decimal("2"))

        post_sale("exchange-reversal-consume-received-stock-001", quantity="2")
        stock_before_reverse = self._stock_quantity()
        self.assertEqual(stock_before_reverse, Decimal("0"))
        movement_count_before = StockMovement.objects.count()

        reversal = self.client.post(
            f"/api/invoice-exchanges/{exchanged.data['id']}/reverse/", {}, format="json",
        )
        self.assertEqual(reversal.status_code, 400, reversal.data)
        self.assertIn("رصيد البضاعة المستلمة", str(reversal.data))
        self.assertEqual(self._stock_quantity(), stock_before_reverse)
        self.assertEqual(StockMovement.objects.count(), movement_count_before)
        self.assertEqual(
            self.client.get(f"/api/invoice-exchanges/?invoice_type=sales&invoice_id={original_sale.data['id']}").data[0]["status"],
            "posted",
        )

    def test_purchase_invoice_exchange_pays_supplier_with_goods_and_cash_and_reverses(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "purchase-exchange-post-001"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        supplier_id = PurchaseInvoice.objects.get(pk=purchase.data["id"]).supplier_id
        cash_account = self.client.post("/api/financial-accounts/", {
            "name": "خزينة مقايضة المورد", "account_type": "cash",
            "currency_code": "EGP", "opening_balance": "5.00",
        }, format="json")
        self.assertEqual(cash_account.status_code, 201, cash_account.data)
        exchange_account_id = cash_account.data["id"]
        stock_before = self._stock_quantity()
        payload = {
            "invoice_type": "purchase", "invoice_id": purchase.data["id"],
            "cash_amount": "5.00", "financial_account_id": exchange_account_id,
            "payment_method": "cash", "idempotency_key": "purchase-exchange-goods-cash-001",
            "goods_lines": [{
                "item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                "quantity": "1", "unit_value": "7.00",
            }],
        }
        exchanged = self.client.post("/api/invoice-exchanges/", payload, format="json")
        self.assertEqual(exchanged.status_code, 201, exchanged.data)
        self.assertEqual(exchanged.data["cash_amount"], "5.00")
        self.assertEqual(exchanged.data["goods_amount"], "7.00")
        self.assertEqual(exchanged.data["total_amount"], "12.00")
        self.assertEqual(self._stock_quantity(), stock_before - Decimal("1"))
        self.assertEqual(self._party_ledger_balance("supplier", supplier_id), Decimal("10.50"))
        open_invoices = self.client.get(
            f"/api/party-open-invoices/?type=suppliers&party_id={supplier_id}"
        )
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        self.assertEqual(open_invoices.data[0]["outstanding"], "10.50")
        exchange_report = self.client.get(
            f"/api/reports/returns/detailed/?mode=invoice-exchange&date_from=2026-12-01&date_to=2026-12-31&branch_id={self.branch.pk}"
        )
        self.assertEqual(exchange_report.status_code, 200, exchange_report.data)
        self.assertEqual(len(exchange_report.data["rows"]), 1)
        self.assertEqual(exchange_report.data["rows"][0][2], "مشتريات")
        self.assertEqual(exchange_report.data["rows"][0][3], purchase.data["invoice_no"])
        self.assertEqual(exchange_report.data["rows"][0][7:9], ["5.00", "7.00"])
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [exchange_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("0.00"))
        # Retry must return the original exchange even though its first posting exhausted the cash account.
        retry = self.client.post("/api/invoice-exchanges/", payload, format="json")
        self.assertEqual(retry.status_code, 201, retry.data)
        self.assertEqual(retry.data["id"], exchanged.data["id"])
        self.assertEqual(self._stock_quantity(), stock_before - Decimal("1"))
        self.assertEqual(self._party_ledger_balance("supplier", supplier_id), Decimal("10.50"))
        reversed_result = self.client.post(
            f"/api/invoice-exchanges/{exchanged.data['id']}/reverse/", {}, format="json",
        )
        self.assertEqual(reversed_result.status_code, 200, reversed_result.data)
        reversed_report = self.client.get(
            f"/api/reports/returns/detailed/?mode=invoice-exchange&date_from=2026-12-01&date_to=2026-12-31&branch_id={self.branch.pk}"
        )
        self.assertEqual(reversed_report.status_code, 200, reversed_report.data)
        self.assertEqual(reversed_report.data["rows"][0][9], "معكوسة")
        self.assertEqual(self._stock_quantity(), stock_before)
        self.assertEqual(self._party_ledger_balance("supplier", supplier_id), Decimal("22.50"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [exchange_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("5.00"))
        reversal_retry = self.client.post(
            f"/api/invoice-exchanges/{exchanged.data['id']}/reverse/", {}, format="json",
        )
        self.assertEqual(reversal_retry.status_code, 200, reversal_retry.data)
        self.assertEqual(reversal_retry.data["status"], "reversed")
        self.assertEqual(self._stock_quantity(), stock_before)
        self.assertEqual(self._party_ledger_balance("supplier", supplier_id), Decimal("22.50"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM v_financial_account_balances WHERE account_id=%s", [exchange_account_id])
            self.assertEqual(Decimal(cursor.fetchone()[0]), Decimal("5.00"))

    def test_invoice_exchange_rejects_over_settlement_and_fractional_item_ids(self):
        purchase = self._create_purchase_invoice(quantity="4", unit_cost="5.00")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "exchange-validation-post-001"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        base = {
            "invoice_type": "purchase", "invoice_id": purchase.data["id"],
            "cash_amount": "0", "idempotency_key": "exchange-over-limit-001",
            "goods_lines": [{"item_id": self.item.pk, "warehouse_id": self.warehouse.pk,
                             "quantity": "1", "unit_value": "25.00"}],
        }
        before = self._stock_quantity()
        self.assertEqual(self.client.post("/api/invoice-exchanges/", base, format="json").status_code, 400)
        invalid = dict(base)
        invalid["idempotency_key"] = "exchange-invalid-item-001"
        invalid["goods_lines"] = [{"item_id": 1.5, "warehouse_id": self.warehouse.pk,
                                   "quantity": "1", "unit_value": "2.00"}]
        self.assertEqual(self.client.post("/api/invoice-exchanges/", invalid, format="json").status_code, 400)
        self.assertEqual(self._stock_quantity(), before)
        supplier_id = PurchaseInvoice.objects.get(pk=purchase.data["id"]).supplier_id
        self.assertEqual(self._party_ledger_balance("supplier", supplier_id), Decimal("20.00"))
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM invoice_exchange_settlements WHERE purchase_invoice_id=%s", [purchase.data["id"]])
            self.assertEqual(cursor.fetchone()[0], 0)
        wrong_account_type = dict(base)
        wrong_account_type.update({
            "idempotency_key": "exchange-wrong-account-method-001",
            "cash_amount": "1.00", "financial_account_id": self.cash_account_id,
            "payment_method": "bank_transfer", "goods_lines": [],
        })
        self.assertEqual(
            self.client.post("/api/invoice-exchanges/", wrong_account_type, format="json").status_code,
            400,
        )


    def test_posted_invoice_correction_preview_is_read_only_and_accounts_for_settlements(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted_purchase = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "correction-preview-stock-001"}, format="json",
        )
        self.assertEqual(posted_purchase.status_code, 200, posted_purchase.data)

        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        posted_sales = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "correction-preview-sales-001"}, format="json",
        )
        self.assertEqual(posted_sales.status_code, 200, posted_sales.data)

        before_stock = self._stock_quantity()
        before_ledger = self._party_ledger_balance("customer", self.customer.pk)
        preview = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/correction-preview/",
            {
                "reason": "تصحيح سعر وكمية بناءً على مراجعة المستند",
                "lines": [{
                    "line_id": SalesInvoiceLine.objects.get(invoice_id=sales.data["id"]).pk,
                    "quantity": "1", "unit_price": "15.00",
                }],
            }, format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["old_total"], "40.00")
        self.assertEqual(preview.data["new_total"], "15.00")
        self.assertEqual(preview.data["total_delta"], "-25.00")
        self.assertEqual(preview.data["new_outstanding"], "15.00")
        self.assertEqual(preview.data["excess_settlement_credit"], "0.00")
        self.assertTrue(preview.data["preview_only"])
        self.assertTrue(preview.data["has_changes"])
        self.assertTrue(preview.data["inventory_feasible"])
        self.assertTrue(preview.data["posting_supported"])
        self.assertFalse(preview.data["posting_blocking_reasons"])
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger)
        invoice = SalesInvoice.objects.get(pk=sales.data["id"])
        self.assertEqual(invoice.total_amount, Decimal("40.00"))
        self.assertEqual(SalesInvoiceLine.objects.get(invoice=invoice).quantity, Decimal("2.000"))
        unchanged = self.client.post(
            f"/api/invoice-management/sales/{invoice.pk}/correction-preview/",
            {"reason": "مراجعة الفاتورة بدون تغيير",
             "lines": [{"line_id": invoice.lines.get().pk, "quantity": "2.000", "unit_price": "20.00"}]},
            format="json",
        )
        self.assertEqual(unchanged.status_code, 200, unchanged.data)
        self.assertFalse(unchanged.data["has_changes"])
        self.assertEqual(unchanged.data["total_delta"], "0.00")

        # Simulate an existing immutable correction document and verify the
        # next preview uses its snapshot, not the original posted invoice.
        line = SalesInvoiceLine.objects.get(invoice=invoice)
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO invoice_corrections
                (sales_invoice_id, idempotency_key, payload_fingerprint, reason, old_total, new_total)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, [invoice.pk, "preview-snapshot-test", "b" * 64,
                  "تصحيح أول للمراجعة", Decimal("40.00"), Decimal("15.00")])
            correction_id = cursor.fetchone()[0]
            cursor.execute("""
                INSERT INTO invoice_correction_lines
                (correction_id, sales_line_id, old_quantity, new_quantity, old_unit_price, new_unit_price)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, [correction_id, line.pk, 2, 1, 20, 15])
        subsequent = self.client.post(
            f"/api/invoice-management/sales/{invoice.pk}/correction-preview/",
            {"reason": "تصحيح ثان بعد مراجعة المستند",
             "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "12.00"}]},
            format="json",
        )
        self.assertEqual(subsequent.status_code, 200, subsequent.data)
        self.assertEqual(subsequent.data["correction_version"], correction_id)
        self.assertEqual(subsequent.data["old_total"], "15.00")
        self.assertEqual(subsequent.data["new_total"], "12.00")
        self.assertEqual(subsequent.data["total_delta"], "-3.00")
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger)



    def test_sales_correction_post_adjusts_stock_and_ledger_once(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "correction-post-stock"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "correction-post-sales"}, format="json",
        ).status_code, 200)
        line = SalesInvoiceLine.objects.get(invoice_id=sales.data["id"])
        url = f"/api/invoice-management/sales/{sales.data['id']}/correction-post/"
        payload = {"reason": "تصحيح كمية وسعر الفاتورة",
                   "idempotency_key": "correction-post-test", "expected_version": None,
                   "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "15.00"}]}
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("customer", self.customer.pk)
        posted = self.client.post(url, payload, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertFalse(posted.data["idempotent"])
        self.assertEqual(self._stock_quantity(), stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger - 25)
        effective = self.client.get(
            f"/api/invoice-management/sales/{sales.data['id']}/correction-preview/"
        )
        self.assertEqual(effective.status_code, 200, effective.data)
        self.assertFalse(effective.data["has_changes"])
        self.assertEqual(effective.data["correction_version"], posted.data["correction_id"])
        self.assertEqual(Decimal(effective.data["lines"][0]["new_quantity"]), Decimal("1"))
        self.assertEqual(Decimal(effective.data["lines"][0]["new_unit_price"]), Decimal("15.00"))
        listing = self.client.get("/api/invoice-management/", {"type": "sales"})
        self.assertEqual(listing.status_code, 200, listing.data)
        listed = next(row for row in listing.data if row["id"] == sales.data["id"])
        self.assertEqual(Decimal(listed["total_amount"]), Decimal("15.00"))
        self.assertEqual(Decimal(listed["original_total_amount"]), Decimal("40.00"))
        open_invoices = self.client.get("/api/party-open-invoices/", {"type": "customers", "party_id": self.customer.pk})
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        corrected = next(row for row in open_invoices.data if row["invoice_id"] == sales.data["id"])
        self.assertEqual(Decimal(corrected["total_amount"]), Decimal("15.00"))
        self.assertEqual(Decimal(corrected["outstanding"]), Decimal("15.00"))
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertTrue(retry.data["idempotent"])
        self.assertEqual(self._stock_quantity(), stock + 1)
        changed = self.client.post(url, {**payload, "reason": "سبب مختلف للتصحيح"}, format="json")
        self.assertEqual(changed.status_code, 400)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger - 25)
        self.assertEqual(SalesInvoiceLine.objects.get(pk=line.pk).quantity, Decimal("2"))
        stale = self.client.post(url, {**payload, "idempotency_key": "correction-post-stale"}, format="json")
        self.assertEqual(stale.status_code, 400, stale.data)
        self.assertEqual(self._stock_quantity(), stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger - 25)

    def test_sequential_sales_corrections_use_latest_version_and_apply_only_delta(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "sequential-base-stock"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        invoice_id = sales.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{invoice_id}/post/",
            {"idempotency_key": "sequential-base-sale"}, format="json",
        ).status_code, 200)
        line = SalesInvoiceLine.objects.get(invoice_id=invoice_id)
        url = f"/api/invoice-management/sales/{invoice_id}/correction-post/"
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("customer", self.customer.pk)

        def payload(key, version, quantity, price):
            return {"reason": "تصحيح متتابع للفحص", "idempotency_key": key,
                    "expected_version": version,
                    "lines": [{"line_id": line.pk, "quantity": quantity, "unit_price": price}]}

        first = self.client.post(url, payload("sequential-first", None, "1", "15.00"), format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(self._stock_quantity(), stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger - 25)

        stale = self.client.post(url, payload("sequential-stale", None, "2", "20.00"), format="json")
        self.assertEqual(stale.status_code, 400, stale.data)
        self.assertEqual(self._stock_quantity(), stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger - 25)

        second = self.client.post(url, payload("sequential-second", first.data["correction_id"], "2", "20.00"), format="json")
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(self._stock_quantity(), stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger)
        effective = self.client.get(f"/api/invoice-management/sales/{invoice_id}/correction-preview/")
        self.assertEqual(effective.status_code, 200, effective.data)
        self.assertEqual(effective.data["correction_version"], second.data["correction_id"])
        self.assertEqual(Decimal(effective.data["new_total"]), Decimal("40.00"))
        self.assertFalse(effective.data["has_changes"])
        history = effective.data["history"]
        self.assertEqual([entry["id"] for entry in history],
                         [second.data["correction_id"], first.data["correction_id"]])
        self.assertEqual(history[0]["reason"], "تصحيح متتابع للفحص")
        self.assertEqual(Decimal(history[0]["old_total"]), Decimal("15.00"))
        self.assertEqual(Decimal(history[0]["new_total"]), Decimal("40.00"))
        self.assertEqual(len(history[0]["lines"]), 1)
        self.assertEqual(Decimal(history[0]["lines"][0]["old_quantity"]), Decimal("1"))
        self.assertEqual(Decimal(history[0]["lines"][0]["new_quantity"]), Decimal("2"))
        self.assertEqual(SalesInvoiceLine.objects.get(pk=line.pk).quantity, Decimal("2"))

    def test_sales_correction_rejects_missing_prior_stock_adjustment(self):
        from django.db import connection
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "missing-movement-stock"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        invoice_id = sales.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{invoice_id}/post/",
            {"idempotency_key": "missing-movement-sale"}, format="json",
        ).status_code, 200)
        line = SalesInvoiceLine.objects.get(invoice_id=invoice_id)
        # Simulate a legacy/incomplete audit record without its stock movement.
        with connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO invoice_corrections
                   (sales_invoice_id,idempotency_key,payload_fingerprint,reason,old_total,new_total)
                   VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                [invoice_id, "missing-movement-synthetic", "0"*64, "تصحيح تاريخي غير مكتمل", "40.00", "20.00"],
            )
            version = cursor.fetchone()[0]
            cursor.execute(
                """INSERT INTO invoice_correction_lines
                   (correction_id,sales_line_id,old_quantity,new_quantity,old_unit_price,new_unit_price)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                [version, line.pk, "2", "1", "20", "20"],
            )
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("customer", self.customer.pk)
        response = self.client.post(
            f"/api/invoice-management/sales/{invoice_id}/correction-post/",
            {"reason": "تصحيح يجب رفضه لعدم تطابق المخزون",
             "idempotency_key": "missing-movement-rejected", "expected_version": version,
             "lines": [{"line_id": line.pk, "quantity": "0.5", "unit_price": "20.00"}]},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(self._stock_quantity(), stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), ledger)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM invoice_corrections WHERE idempotency_key=%s", ["missing-movement-rejected"])
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_sales_correction_return_uses_invoice_cost_not_later_receipt_cost(self):
        from .models import StockMovement
        first_purchase = self._create_purchase_invoice(quantity="2", unit_cost="4.00")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{first_purchase.data['id']}/post/",
            {"idempotency_key": "return-cost-first-receipt"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        invoice_id = sales.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{invoice_id}/post/",
            {"idempotency_key": "return-cost-base-sale"}, format="json",
        ).status_code, 200)
        line = SalesInvoiceLine.objects.get(invoice_id=invoice_id)
        original_cost = line.original_unit_cost
        self.assertEqual(original_cost, Decimal("4.00"))
        later_purchase = self._create_purchase_invoice(quantity="2", unit_cost="10.00")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{later_purchase.data['id']}/post/",
            {"idempotency_key": "return-cost-later-receipt"}, format="json",
        ).status_code, 200)
        result = self.client.post(
            f"/api/invoice-management/sales/{invoice_id}/correction-post/",
            {"reason": "إرجاع كمية بعد توريد بتكلفة مختلفة",
             "idempotency_key": "return-cost-correction", "expected_version": None,
             "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "20.00"}]},
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.data)
        movement = StockMovement.objects.get(
            idempotency_key=f"invoice-correction:{result.data['correction_id']}:line:{line.pk}"
        )
        self.assertEqual(movement.direction, 1)
        self.assertEqual(movement.unit_cost, original_cost)

    def test_sales_correction_restores_cost_when_stock_was_exhausted(self):
        from .models import StockMovement
        purchase = self._create_purchase_invoice(quantity="2", unit_cost="4.50")
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "exhausted-purchase"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "exhausted-sales"}, format="json",
        ).status_code, 200)
        self.assertEqual(self._stock_quantity(), 0)
        line = SalesInvoiceLine.objects.get(invoice_id=sales.data["id"])
        original_cost = line.original_unit_cost
        self.assertIsNotNone(original_cost)
        result = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/correction-post/",
            {"reason": "تخفيض كمية فاتورة مستهلكة للمخزون",
             "idempotency_key": "exhausted-correction", "expected_version": None,
             "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "20.00"}]},
            format="json",
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self._stock_quantity(), 1)
        movement = StockMovement.objects.get(
            idempotency_key=f"invoice-correction:{result.data['correction_id']}:line:{line.pk}"
        )
        self.assertEqual(movement.unit_cost, original_cost)

    def test_purchase_correction_quantity_adds_stock_and_supplier_balance_once(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        posted = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-correction-base"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        from core.models import PurchaseInvoiceLine
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        payload = {
            "reason": "تصحيح كمية فاتورة المشتريات",
            "idempotency_key": "purchase-correction-once",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "7", "unit_cost": "4.50"}],
        }
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        result = self.client.post(url, payload, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self._stock_quantity(), stock + 2)
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertTrue(retry.data["idempotent"])
        self.assertEqual(self._stock_quantity(), stock + 2)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), ledger + 9)
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).quantity, Decimal("5"))
        open_invoices = self.client.get("/api/party-open-invoices/", {"type": "suppliers", "party_id": line.invoice.supplier_id})
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        corrected = next(row for row in open_invoices.data if row["invoice_id"] == invoice_id)
        self.assertEqual(Decimal(corrected["total_amount"]), Decimal("31.50"))
        self.assertEqual(Decimal(corrected["outstanding"]), Decimal("31.50"))

    def test_purchase_correction_after_partial_payment_creates_supplier_credit_once(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-correction-paid-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        funded_account = self.client.post("/api/financial-accounts/", {
            "name": "خزينة ممولة لتصحيح المشتريات", "account_type": "cash",
            "currency_code": "EGP", "opening_balance": "100.00",
        }, format="json")
        self.assertEqual(funded_account.status_code, 201, funded_account.data)
        payment = self.client.post("/api/party-settlements/", {
            "party_type": "suppliers", "party_id": line.invoice.supplier_id,
            "financial_account_id": funded_account.data["id"], "amount": "18.00",
            "settlement_date": "2026-12-21", "payment_method": "cash",
            "idempotency_key": "purchase-correction-paid-payment",
            "allocations": [{"invoice_id": invoice_id, "amount": "18.00"}],
        }, format="json")
        self.assertEqual(payment.status_code, 201, payment.data)
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        payload = {"reason": "تصحيح فاتورة مشتريات بعد السداد",
                   "idempotency_key": "purchase-correction-paid-post",
                   "expected_version": None,
                   "lines": [{"line_id": line.pk, "quantity": "2", "unit_cost": "4.50"}]}
        preview = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/correction-preview/",
            payload, format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["already_settled"], "18.00")
        self.assertEqual(preview.data["new_outstanding"], "0.00")
        self.assertEqual(preview.data["excess_settlement_credit"], "9.00")
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        posted = self.client.post(url, payload, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(self._stock_quantity(), stock - 3)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), ledger - Decimal("13.50"))
        open_invoices = self.client.get("/api/party-open-invoices/", {
            "type": "suppliers", "party_id": line.invoice.supplier_id,
        })
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        self.assertNotIn(invoice_id, [row["invoice_id"] for row in open_invoices.data])
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertTrue(retry.data["idempotent"])
        self.assertEqual(self._stock_quantity(), stock - 3)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), ledger - Decimal("13.50"))

    def test_purchase_quantity_increase_after_partial_sale_preserves_sales_cost(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-qty-after-sale-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        sale = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "3", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sale.data['id']}/post/",
            {"idempotency_key": "purchase-qty-after-sale-issue"}, format="json",
        ).status_code, 200)
        sale_line = SalesInvoiceLine.objects.get(invoice_id=sale.data["id"])
        self.assertEqual(sale_line.original_unit_cost, Decimal("4.5000"))
        before_stock = self._stock_quantity()
        before_supplier = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        result = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/correction-post/",
            {
                "reason": "Increase received quantity after partial sale",
                "idempotency_key": "purchase-qty-after-sale-correction",
                "expected_version": None,
                "lines": [{"line_id": line.pk, "quantity": "7", "unit_cost": "4.50"}],
            }, format="json",
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self._stock_quantity(), before_stock + 2)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), before_supplier + Decimal("9.00"))
        self.assertEqual(SalesInvoiceLine.objects.get(pk=sale_line.pk).original_unit_cost, Decimal("4.5000"))

    def test_purchase_cost_only_correction_revalues_untouched_inventory(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-cost-only-untouched-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        before_stock = self._stock_quantity()
        before_supplier = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        payload = {
            "reason": "Correct cost before any stock issue",
            "idempotency_key": "purchase-cost-only-untouched-revalue",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "6.00"}],
        }
        preview = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/correction-preview/",
            {"reason": payload["reason"], "lines": payload["lines"]}, format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertTrue(preview.data["posting_supported"], preview.data)
        result = self.client.post(url, payload, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(
            self._party_ledger_balance("supplier", line.invoice.supplier_id),
            before_supplier + Decimal("7.50"),
        )
        from core.services.invoices import _average_stock_cost
        on_hand, average = _average_stock_cost(
            warehouse_id=self.warehouse.pk, item_id=self.item.pk,
        )
        self.assertEqual(on_hand, Decimal("5"))
        self.assertEqual(average, Decimal("6.0000"))
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).unit_cost, Decimal("4.50"))
        self.assertEqual(StockMovement.objects.filter(
            idempotency_key__startswith=f"invoice-correction:{result.data['correction_id']}:line:{line.pk}:revalue-"
        ).count(), 2)

    def test_purchase_cost_revaluation_uses_latest_snapshot_on_sequential_corrections(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-sequential-revalue-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        initial_supplier = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        first = self.client.post(url, {
            "reason": "First verified cost correction",
            "idempotency_key": "purchase-sequential-revalue-one",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "6.00"}],
        }, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        second_preview = self.client.get(
            f"/api/invoice-management/purchase/{invoice_id}/correction-preview/"
        )
        self.assertEqual(second_preview.status_code, 200, second_preview.data)
        self.assertEqual(second_preview.data["correction_version"], first.data["correction_id"])
        self.assertEqual(second_preview.data["lines"][0]["new_unit_price"], "6.00")
        second = self.client.post(url, {
            "reason": "Second verified cost correction",
            "idempotency_key": "purchase-sequential-revalue-two",
            "expected_version": first.data["correction_id"],
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "7.00"}],
        }, format="json")
        self.assertEqual(second.status_code, 200, second.data)
        from core.services.invoices import _average_stock_cost
        on_hand, average = _average_stock_cost(
            warehouse_id=self.warehouse.pk, item_id=self.item.pk,
        )
        self.assertEqual(on_hand, Decimal("5"))
        self.assertEqual(average, Decimal("7.0000"))
        self.assertEqual(
            self._party_ledger_balance("supplier", line.invoice.supplier_id),
            initial_supplier + Decimal("12.50"),
        )
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).unit_cost, Decimal("4.50"))

    def test_purchase_correction_stale_version_rejects_without_writes(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-stale-version-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        first = self.client.post(url, {
            "reason": "First purchase correction",
            "idempotency_key": "purchase-stale-version-first",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "4", "unit_cost": "4.50"}],
        }, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        movements = StockMovement.objects.count()
        stale = self.client.post(url, {
            "reason": "Correction based on stale invoice",
            "idempotency_key": "purchase-stale-version-second",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "3", "unit_cost": "4.50"}],
        }, format="json")
        self.assertEqual(stale.status_code, 400, stale.data)
        self.assertEqual(self._stock_quantity(), stock)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), ledger)
        self.assertEqual(StockMovement.objects.count(), movements)
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM invoice_corrections WHERE purchase_invoice_id = %s", [invoice_id])
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_purchase_cost_revaluation_rechecks_stock_after_preview(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-recheck-base"}, format="json",
        ).status_code, 200)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        correction_url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        payload = {
            "reason": "Cost correction preview before stock issue",
            "idempotency_key": "purchase-recheck-stale-preview",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "6.00"}],
        }
        preview = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/correction-preview/",
            {"reason": payload["reason"], "lines": payload["lines"]}, format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertTrue(preview.data["posting_supported"], preview.data)

        sale = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "1", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sale.data['id']}/post/",
            {"idempotency_key": "purchase-recheck-stock-issue"}, format="json",
        ).status_code, 200)

        stock = self._stock_quantity()
        supplier_balance = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        movement_count = StockMovement.objects.count()
        rejected = self.client.post(correction_url, payload, format="json")
        self.assertEqual(rejected.status_code, 400, rejected.data)
        self.assertEqual(self._stock_quantity(), stock)
        self.assertEqual(
            self._party_ledger_balance("supplier", line.invoice.supplier_id), supplier_balance,
        )
        self.assertEqual(StockMovement.objects.count(), movement_count)
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).unit_cost, Decimal("4.50"))

    def test_purchase_cost_only_post_is_atomic_and_rejected(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        invoice_id = purchase.data["id"]
        posted = self.client.post(
            f"/api/invoice-management/purchase/{invoice_id}/post/",
            {"idempotency_key": "purchase-cost-guard-base"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        line = PurchaseInvoiceLine.objects.get(invoice_id=invoice_id)
        sale = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "3", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        sale_posted = self.client.post(
            f"/api/invoice-management/sales/{sale.data['id']}/post/",
            {"idempotency_key": "purchase-cost-guard-partial-sale"}, format="json",
        )
        self.assertEqual(sale_posted.status_code, 200, sale_posted.data)
        stock = self._stock_quantity()
        ledger = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        movements = StockMovement.objects.count()
        url = f"/api/invoice-management/purchase/{invoice_id}/correction-post/"
        payload = {
            "reason": "Correct purchase cost without changing quantity",
            "idempotency_key": "purchase-cost-guard-rejected",
            "expected_version": None,
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "6.00"}],
        }
        rejected = self.client.post(url, payload, format="json")
        self.assertEqual(rejected.status_code, 400, rejected.data)
        self.assertEqual(self._stock_quantity(), stock)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), ledger)
        self.assertEqual(StockMovement.objects.count(), movements)
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).unit_cost, Decimal("4.50"))
        preview = self.client.get(f"/api/invoice-management/purchase/{invoice_id}/correction-preview/")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertIsNone(preview.data["correction_version"])

    def test_posted_invoice_correction_preview_blocks_insufficient_stock_and_invalid_line_set(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "correction-preview-stock-002"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "correction-preview-sales-002"}, format="json",
        ).status_code, 200)
        line_id = SalesInvoiceLine.objects.get(invoice_id=sales.data["id"]).pk
        url = f"/api/invoice-management/sales/{sales.data['id']}/correction-preview/"
        payload = {
            "reason": "زيادة كمية الفاتورة بعد مراجعة العميل",
            "lines": [{"line_id": line_id, "quantity": "10", "unit_price": "20.00"}],
        }
        blocked = self.client.post(url, payload, format="json")
        self.assertEqual(blocked.status_code, 200, blocked.data)
        self.assertFalse(blocked.data["inventory_feasible"])
        self.assertFalse(blocked.data["inventory_checks"][0]["sufficient"])
        missing_line = self.client.post(url, {
            "reason": payload["reason"], "lines": [],
        }, format="json")
        self.assertEqual(missing_line.status_code, 400)
        for quantity, price in (("1.0001", "20.00"), ("1", "20.001"), ("100000000000", "1.00"), ("1e-100000", "20.00"), ("1", "1e-100000")):
            with self.subTest(quantity=quantity, price=price):
                invalid = self.client.post(url, {
                    "reason": payload["reason"],
                    "lines": [{"line_id": line_id, "quantity": quantity, "unit_price": price}],
                }, format="json")
                self.assertEqual(invalid.status_code, 400, invalid.data)



    def test_invoice_creation_rejects_repeated_item_before_correction(self):
        # The invoice API prohibits duplicate items, so a correction preview
        # cannot be tested by creating an invalid duplicate-line invoice.
        before_stock = self._stock_quantity()
        before_ledger = self._party_ledger_balance("customer", self.customer.pk)
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [
                {"item_id": self.item.pk, "quantity": "2", "unit_price": "10.00"},
                {"item_id": self.item.pk, "quantity": "2", "unit_price": "11.00"},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("تكرار الصنف", response.data["error"])
        self.assertFalse(SalesInvoice.objects.filter(customer_id=self.customer.pk, invoice_date="2026-12-21").exists())

        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger)

    def test_purchase_invoice_creation_rejects_duplicate_items_without_writes(self):
        supplier = Supplier.objects.create(
            code=f"S-{uuid4().hex[:8]}", name="مورد منع التكرار",
            phone="", address="", is_active=True,
        )
        before_stock = self._stock_quantity()
        before_ledger = self._party_ledger_balance("supplier", supplier.pk)
        response = self.client.post("/api/invoice-management/", {
            "invoice_type": "purchase", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "supplier_id": supplier.pk,
            "lines": [
                {"item_id": self.item.pk, "quantity": "2", "unit_cost": "4.50"},
                {"item_id": self.item.pk, "quantity": "3", "unit_cost": "5.00"},
            ],
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("تكرار الصنف", response.data["error"])
        self.assertFalse(PurchaseInvoice.objects.filter(supplier_id=supplier.pk).exists())
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("supplier", supplier.pk), before_ledger)

    def test_correction_document_schema_preserves_immutable_audit(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "schema-audit-post"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        line = PurchaseInvoiceLine.objects.get(invoice_id=purchase.data["id"])
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO invoice_corrections
                (purchase_invoice_id, idempotency_key, payload_fingerprint, reason, old_total, new_total)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, [purchase.data["id"], "schema-audit-test", "a" * 64,
                    "اختبار سجل التصحيح", Decimal("22.50"), Decimal("18.00")])
            correction_id = cursor.fetchone()[0]
            cursor.execute("""
                INSERT INTO invoice_correction_lines
                (correction_id, purchase_line_id, old_quantity, new_quantity, old_unit_price, new_unit_price)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, [correction_id, line.pk, 5, 4, Decimal("4.50"), Decimal("4.50")])
            correction_line_id = cursor.fetchone()[0]
        with self.assertRaises(DatabaseError):
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("UPDATE invoice_corrections SET reason = 'changed' WHERE id = %s", [correction_id])
        with self.assertRaises(DatabaseError):
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("DELETE FROM invoice_correction_lines WHERE id = %s", [correction_line_id])
        self.assertEqual(PurchaseInvoiceLine.objects.get(pk=line.pk).quantity, Decimal("5"))

    def test_purchase_correction_preview_checks_stock_without_writes(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        posted = self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "correction-preview-purchase-post"}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        line = PurchaseInvoiceLine.objects.get(invoice_id=purchase.data["id"])
        before_stock = self._stock_quantity()
        before_ledger = self._party_ledger_balance("supplier", line.invoice.supplier_id)
        url = f"/api/invoice-management/purchase/{purchase.data['id']}/correction-preview/"
        preview = self.client.post(url, {
            "reason": "تصحيح كمية وتكلفة فاتورة الشراء",
            "lines": [{"line_id": line.pk, "quantity": "2", "unit_cost": "6.00"}],
        }, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["new_total"], "12.00")
        self.assertTrue(preview.data["inventory_feasible"])
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), before_ledger)
        self.assertEqual(PurchaseInvoice.objects.get(pk=purchase.data["id"]).total_amount, Decimal("22.50"))


        sale = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "4", "unit_price": "10.00"}],
        }, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        sale_posted = self.client.post(
            f"/api/invoice-management/sales/{sale.data['id']}/post/",
            {"idempotency_key": "correction-preview-purchase-stock-consumed"}, format="json",
        )
        self.assertEqual(sale_posted.status_code, 200, sale_posted.data)
        remaining = self._stock_quantity()
        cost_only = self.client.post(url, {
            "reason": "Purchase cost correction after partial sale",
            "lines": [{"line_id": line.pk, "quantity": "5", "unit_cost": "6.00"}],
        }, format="json")
        self.assertEqual(cost_only.status_code, 200, cost_only.data)
        self.assertTrue(cost_only.data["inventory_feasible"])
        self.assertTrue(cost_only.data["has_changes"])
        self.assertFalse(cost_only.data["posting_supported"])
        self.assertTrue(cost_only.data["posting_blocking_reasons"])
        self.assertEqual(self._stock_quantity(), remaining)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), before_ledger)
        blocked = self.client.post(url, {
            "reason": "تصحيح كمية الشراء بما يتجاوز المخزون",
            "lines": [{"line_id": line.pk, "quantity": "2", "unit_cost": "4.50"}],
        }, format="json")
        self.assertEqual(blocked.status_code, 200, blocked.data)
        self.assertFalse(blocked.data["inventory_feasible"])
        self.assertEqual(self._stock_quantity(), remaining)
        self.assertEqual(self._party_ledger_balance("supplier", line.invoice.supplier_id), before_ledger)

    def test_sales_correction_preview_reports_excess_allocated_settlement(self):
        purchase = self._create_purchase_invoice(quantity="5", unit_cost="4.50")
        self.assertEqual(purchase.status_code, 201, purchase.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/purchase/{purchase.data['id']}/post/",
            {"idempotency_key": "correction-preview-settled-stock"}, format="json",
        ).status_code, 200)
        sales = self.client.post("/api/invoice-management/", {
            "invoice_type": "sales", "invoice_date": "2026-12-21",
            "branch_id": self.branch.pk, "warehouse_id": self.warehouse.pk,
            "customer_id": self.customer.pk,
            "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "20.00"}],
        }, format="json")
        self.assertEqual(sales.status_code, 201, sales.data)
        self.assertEqual(self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/post/",
            {"idempotency_key": "correction-preview-settled-sale"}, format="json",
        ).status_code, 200)
        receipt = self.client.post("/api/party-settlements/", {
            "party_type": "customers", "party_id": self.customer.pk,
            "financial_account_id": self.cash_account_id, "amount": "30.00",
            "settlement_date": "2026-12-21", "payment_method": "cash",
            "idempotency_key": "correction-preview-settled-receipt",
            "allocations": [{"invoice_id": sales.data["id"], "amount": "30.00"}],
        }, format="json")
        self.assertEqual(receipt.status_code, 201, receipt.data)
        line = SalesInvoiceLine.objects.get(invoice_id=sales.data["id"])
        before_stock = self._stock_quantity()
        before_ledger = self._party_ledger_balance("customer", self.customer.pk)
        preview = self.client.post(
            f"/api/invoice-management/sales/{sales.data['id']}/correction-preview/",
            {"reason": "تخفيض قيمة الفاتورة بعد التسوية",
             "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "10.00"}]},
            format="json",
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["already_settled"], "30.00")
        self.assertEqual(preview.data["new_outstanding"], "0.00")
        self.assertEqual(preview.data["excess_settlement_credit"], "20.00")
        self.assertEqual(self._stock_quantity(), before_stock)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger)
        payload = {"reason": "تخفيض قيمة الفاتورة بعد التسوية", "idempotency_key": "correction-after-partial-payment", "expected_version": None,
                   "lines": [{"line_id": line.pk, "quantity": "1", "unit_price": "10.00"}]}
        url = f"/api/invoice-management/sales/{sales.data['id']}/correction-post/"
        posted = self.client.post(url, payload, format="json")
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(self._stock_quantity(), before_stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger - 30)
        open_invoices = self.client.get("/api/party-open-invoices/", {"type": "customers", "party_id": self.customer.pk})
        self.assertEqual(open_invoices.status_code, 200, open_invoices.data)
        self.assertNotIn(sales.data["id"], [row["invoice_id"] for row in open_invoices.data])
        retry = self.client.post(url, payload, format="json")
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertTrue(retry.data["idempotent"])
        self.assertEqual(self._stock_quantity(), before_stock + 1)
        self.assertEqual(self._party_ledger_balance("customer", self.customer.pk), before_ledger - 30)
        open_after_retry = self.client.get("/api/party-open-invoices/", {"type": "customers", "party_id": self.customer.pk})
        self.assertEqual(open_after_retry.status_code, 200, open_after_retry.data)
        self.assertNotIn(sales.data["id"], [row["invoice_id"] for row in open_after_retry.data])
        accounts_after_retry = self.client.get("/api/financial-accounts/")
        self.assertEqual(accounts_after_retry.status_code, 200, accounts_after_retry.data)
        cash = next(row for row in accounts_after_retry.data if row["id"] == self.cash_account_id)
        self.assertEqual(cash["balance"], "30.00")
