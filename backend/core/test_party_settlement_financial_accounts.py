from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from .models import Customer, Supplier


class PartySettlementFinancialAccountTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.token = uuid4().hex[:10].upper()
        user = get_user_model().objects.create_superuser(
            username=f"finance-admin-{self.token}",
            email=f"finance-admin-{self.token}@example.test",
            password="Strong-Finance-Password-2026!",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=user)
        self.customer = Customer.objects.create(
            code=f"FIN-C-{self.token}", name="Financial Test Customer",
        )
        self.supplier = Supplier.objects.create(
            code=f"FIN-S-{self.token}", name="Financial Test Supplier",
        )

    def create_account(self, opening_balance):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_accounts
                  (code, name, account_type, currency_code, opening_balance, is_active)
                VALUES (%s, %s, 'cash', 'EGP', %s, TRUE)
                RETURNING id
                """,
                [f"FIN-CA-{self.token}", "Financial Test Cashbox", opening_balance],
            )
            return cursor.fetchone()[0]

    def post_settlement(self, party_type, party_id, account_id, amount, key):
        return self.client.post("/api/party-settlements/", {
            "party_type": party_type,
            "party_id": party_id,
            "financial_account_id": account_id,
            "amount": str(amount),
            "payment_method": "cash",
            "settlement_date": "2026-12-25",
            "reference_no": f"REF-{key}",
            "notes": "",
            "allocations": [],
            "idempotency_key": key,
        }, format="json")

    def account_balance(self, account_id):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                [account_id],
            )
            return Decimal(cursor.fetchone()[0])

    def test_supplier_payment_is_rejected_when_cashbox_balance_is_insufficient(self):
        account_id = self.create_account("5.00")
        response = self.post_settlement(
            "suppliers", self.supplier.pk, account_id, "20.00",
            f"supplier-low-{self.token}",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(self.account_balance(account_id), Decimal("5.00"))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM party_settlements WHERE idempotency_key = %s",
                [f"supplier-low-{self.token}"],
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_supplier_payment_reduces_cashbox_without_overdraft(self):
        account_id = self.create_account("50.00")
        response = self.post_settlement(
            "suppliers", self.supplier.pk, account_id, "20.00",
            f"supplier-ok-{self.token}",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.account_balance(account_id), Decimal("30.00"))

    def test_customer_receipt_reversal_is_rejected_when_cashbox_was_spent(self):
        account_id = self.create_account("5.00")
        response = self.post_settlement(
            "customers", self.customer.pk, account_id, "20.00",
            f"customer-receipt-{self.token}",
        )
        self.assertEqual(response.status_code, 201, response.data)
        settlement_id = response.data["id"]

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO financial_account_transactions
                  (account_id, settlement_id, transaction_type, direction, amount, reference_no, idempotency_key)
                VALUES (%s, NULL, 'adjustment', -1, %s, %s, %s)
                """,
                [account_id, Decimal("20.00"), "SPENT-AFTER-RECEIPT",
                 f"spend-after-receipt-{self.token}"],
            )
        self.assertEqual(self.account_balance(account_id), Decimal("5.00"))

        reversed_response = self.client.post(
            f"/api/party-settlements/{settlement_id}/reverse/", {}, format="json",
        )
        self.assertEqual(reversed_response.status_code, 400, reversed_response.data)
        self.assertEqual(self.account_balance(account_id), Decimal("5.00"))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT status FROM party_settlements WHERE id = %s",
                [settlement_id],
            )
            self.assertEqual(cursor.fetchone()[0], "posted")
            cursor.execute(
                "SELECT COUNT(*) FROM financial_account_transactions WHERE idempotency_key = %s",
                [f"settlement-cash-reversal:{settlement_id}"],
            )
            self.assertEqual(cursor.fetchone()[0], 0)


    def test_malformed_settlement_allocation_is_rejected_without_side_effects(self):
        account_id = self.create_account("100.00")
        response = self.client.post("/api/party-settlements/", {
            "party_type": "customers",
            "party_id": self.customer.pk,
            "financial_account_id": account_id,
            "amount": "25.00",
            "payment_method": "cash",
            "settlement_date": "2026-12-25",
            "allocations": [None],
            "idempotency_key": f"malformed-allocation-{self.token}",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(self.account_balance(account_id), Decimal("100.00"))
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM party_settlements WHERE idempotency_key = %s",
                [f"malformed-allocation-{self.token}"],
            )
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute(
                "SELECT COUNT(*) FROM financial_account_transactions WHERE idempotency_key = %s",
                [f"settlement-cash-malformed-allocation-{self.token}"],
            )
            self.assertEqual(cursor.fetchone()[0], 0)
