import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import Client, TestCase
from django.urls import reverse


class UserAndRoleManagementTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(
            username="management-admin",
            password="Strong-Admin-Password-2026!",
            first_name="Admin",
        )
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.admin)
        self.client.get(reverse("auth-csrf"))
        self.token = self.client.cookies["csrftoken"].value

    def post(self, url, payload):
        return self.client.post(
            url, data=json.dumps(payload), content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )

    def patch(self, url, payload):
        return self.client.patch(
            url, data=json.dumps(payload), content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )

    def test_admin_can_create_role_and_assign_core_permissions(self):
        permission = Permission.objects.filter(content_type__app_label="core").first()
        self.assertIsNotNone(permission)
        response = self.post(reverse("auth-roles"), {
            "name": "فاحص المرتجعات", "permission_ids": [permission.pk],
        })
        self.assertEqual(response.status_code, 201)
        group = Group.objects.get(pk=response.json()["id"])
        self.assertEqual(list(group.permissions.values_list("id", flat=True)), [permission.pk])

    def test_admin_can_create_user_assign_role_and_deactivate(self):
        group = Group.objects.create(name="موظف مخزن")
        response = self.post(reverse("auth-users"), {
            "username": "warehouse-user", "first_name": "Warehouse User",
            "password": "Strong-Warehouse-Password-2026!", "role_id": group.pk,
        })
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(username="warehouse-user")
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.groups.filter(pk=group.pk).exists())

        response = self.patch(reverse("auth-user-detail", args=[user.pk]), {
            "is_active": False, "password": "New-Warehouse-Password-2026!",
        })
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password("New-Warehouse-Password-2026!"))

    def test_admin_cannot_create_or_set_short_passwords(self):
        response = self.post(reverse("auth-users"), {
            "username": "short-password-user", "first_name": "Short Password",
            "password": "TooShort1!", 
        })
        self.assertEqual(response.status_code, 400)

        group = Group.objects.create(name="Short Password Role")
        user = get_user_model().objects.create_user(
            username="existing-password-user", password="Existing-Strong-Password-2026!",
        )
        response = self.patch(reverse("auth-user-detail", args=[user.pk]), {
            "password": "TooShort1!",
        })
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertTrue(user.check_password("Existing-Strong-Password-2026!"))

    def test_non_superuser_cannot_manage_users_or_roles(self):
        user = get_user_model().objects.create_user(
            username="ordinary-user", password="Ordinary-Password-2026!",
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("auth-users")).status_code, 403)
        self.assertEqual(self.client.get(reverse("auth-roles")).status_code, 403)

    def test_user_list_does_not_expose_passwords(self):
        response = self.client.get(reverse("auth-users"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("users", response.json())
        self.assertNotIn("password", json.dumps(response.json()).lower())


class RoleEnforcementTests(TestCase):
    def test_group_permissions_control_return_api_access(self):
        User = get_user_model()
        user = User.objects.create_user(
            username="limited-operator", password="Limited-Operator-Password-2026!",
        )
        client = Client()
        client.force_login(user)
        denied = client.get(reverse("return-list-create"))
        self.assertEqual(denied.status_code, 403)

        from django.contrib.auth.models import Permission
        permission = Permission.objects.get(
            content_type__app_label="core",
            codename="view_returnheader",
        )
        group = Group.objects.create(name="Return Viewer")
        group.permissions.add(permission)
        user.groups.add(group)
        allowed = client.get(reverse("return-list-create"))
        self.assertEqual(allowed.status_code, 200)

    
    def test_customer_permissions_cannot_read_supplier_ledgers_or_settlements(self):
        user = get_user_model().objects.create_user(
            username="customer-ledger-viewer", password="Customer-Viewer-Password-2026!",
        )
        customer_permissions = Permission.objects.filter(
            content_type__app_label="core",
            codename__in=[
                "view_customerbalancetransaction",
                "view_salesinvoice",
            ],
        )
        group = Group.objects.create(name="Customer Ledger Viewers")
        group.permissions.set(customer_permissions)
        user.groups.add(group)
        client = Client()
        client.force_login(user)

        self.assertEqual(client.get("/api/party-balances/?type=customers").status_code, 200)
        self.assertEqual(client.get("/api/party-balances/?type=suppliers").status_code, 403)
        self.assertEqual(client.get("/api/party-ledger/?type=customers&party_id=1").status_code, 200)
        self.assertEqual(client.get("/api/party-ledger/?type=suppliers&party_id=1").status_code, 403)
        self.assertEqual(client.get("/api/party-settlements/?type=customers").status_code, 200)
        self.assertEqual(client.get("/api/party-settlements/?type=suppliers").status_code, 403)
        self.assertEqual(client.get("/api/party-open-invoices/?type=suppliers&party_id=1").status_code, 403)

    def test_sales_invoice_permission_does_not_grant_purchase_invoice_access(self):
        user = get_user_model().objects.create_user(
            username="sales-invoice-viewer", password="Sales-Viewer-Password-2026!",
        )
        permission = Permission.objects.get(
            content_type__app_label="core", codename="view_salesinvoice",
        )
        group = Group.objects.create(name="Sales Invoice Viewers")
        group.permissions.add(permission)
        user.groups.add(group)
        client = Client()
        client.force_login(user)

        self.assertEqual(client.get("/api/invoice-management/?type=sales").status_code, 200)
        self.assertEqual(client.get("/api/invoice-management/?type=purchase").status_code, 403)

    def test_financial_account_permissions_separate_view_and_create(self):
        user = get_user_model().objects.create_user(
            username="cash-account-operator", password="Cash-Operator-Password-2026!",
        )
        add_permission = Permission.objects.get(
            content_type__app_label="core", codename="add_financialaccount",
        )
        group = Group.objects.create(name="Financial Account Creators")
        group.permissions.add(add_permission)
        user.groups.add(group)
        client = Client()
        client.force_login(user)

        response = client.post(
            "/api/financial-accounts/",
            data=json.dumps({
                "name": "خزينة صلاحية اختبار", "account_type": "cash",
                "currency_code": "EGP", "opening_balance": "0.00",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        self.assertEqual(client.get("/api/financial-accounts/").status_code, 403)

    def test_superuser_bypasses_module_permissions(self):
        admin = get_user_model().objects.create_superuser(
            username="root-role-bypass", password="Root-Password-2026!",
        )
        client = Client()
        client.force_login(admin)
        self.assertEqual(client.get(reverse("return-list-create")).status_code, 200)
