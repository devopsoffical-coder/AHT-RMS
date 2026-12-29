from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from rest_framework.test import APITestCase

from .models import Branch, Unit, Customer, Item


class MasterDataApiTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username=f"master-api-{uuid4().hex[:8]}",
            password="Test-Only-Password-2026!",
        )
        role = Group.objects.create(name=f"master-test-role-{uuid4().hex[:8]}")
        role.permissions.set(Permission.objects.filter(content_type__app_label="core"))
        self.user.groups.add(role)
        self.client.force_authenticate(user=self.user)

    def test_customer_can_be_created_updated_and_deactivated_from_api(self):
        response = self.client.post("/api/master-data/customers/", {
            "code": f"C-{uuid4().hex[:8]}",
            "name": "عميل اختبار",
            "phone": "01000000000",
            "opening_balance": "125.50",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        customer_id = response.data["id"]

        response = self.client.patch(
            f"/api/master-data/customers/{customer_id}/",
            {"name": "عميل بعد التعديل"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["name"], "عميل بعد التعديل")

        response = self.client.delete(f"/api/master-data/customers/{customer_id}/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(Customer.objects.get(pk=customer_id).is_active)

    def test_customer_code_is_generated_when_omitted(self):
        response = self.client.post("/api/master-data/customers/", {
            "name": "عميل بكود تلقائي",
            "phone": "01000000000",
            "opening_balance": "0",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertRegex(response.data["code"], r"^CUS-\d{6}$")

    def test_item_creation_requires_an_existing_unit(self):
        unit = Unit.objects.create(code=f"U-{uuid4().hex[:8]}", name="قطعة")
        response = self.client.post("/api/master-data/items/", {
            "code": f"I-{uuid4().hex[:8]}",
            "name": "صنف اختبار",
            "unit_id": unit.pk,
            "track_lot": True,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        item = Item.objects.get(pk=response.data["id"])
        self.assertEqual(item.unit_id, unit.pk)
        self.assertTrue(item.track_lot)

    def test_item_model_is_trimmed_and_length_validated_on_create_and_update(self):
        unit = Unit.objects.create(code=f"UM-{uuid4().hex[:8]}", name="قطعة")
        created = self.client.post("/api/master-data/items/", {
            "code": f"IM-{uuid4().hex[:8]}",
            "name": "صنف بطراز",
            "unit_id": unit.pk,
            "model": "  MODEL-ONE  ",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        item_id = created.data["id"]
        self.assertEqual(created.data["model"], "MODEL-ONE")

        too_long = self.client.patch(
            f"/api/master-data/items/{item_id}/",
            {"model": "X" * 101},
            format="json",
        )
        self.assertEqual(too_long.status_code, 400, too_long.data)
        self.assertEqual(Item.objects.get(pk=item_id).model, "MODEL-ONE")

        updated = self.client.patch(
            f"/api/master-data/items/{item_id}/",
            {"model": "  MODEL-TWO  "},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["model"], "MODEL-TWO")

        cleared = self.client.patch(
            f"/api/master-data/items/{item_id}/",
            {"model": None},
            format="json",
        )
        self.assertEqual(cleared.status_code, 200, cleared.data)
        self.assertEqual(cleared.data["model"], "")

    def test_warehouse_must_belong_to_an_active_branch(self):
        branch = Branch.objects.create(code=f"B-{uuid4().hex[:8]}", name="فرع اختبار")
        response = self.client.post("/api/master-data/warehouses/", {
            "branch_id": branch.pk,
            "code": f"W-{uuid4().hex[:8]}",
            "name": "مخزن اختبار",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)

        branch.is_active = False
        branch.save(update_fields=["is_active"])
        response = self.client.post("/api/master-data/warehouses/", {
            "branch_id": branch.pk,
            "code": f"W2-{uuid4().hex[:8]}",
            "name": "مخزن غير مسموح",
        }, format="json")
        self.assertEqual(response.status_code, 404)
