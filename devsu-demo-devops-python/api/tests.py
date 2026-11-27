from django.urls import reverse
from rest_framework.test import APITestCase

from .models import User


class TestUserView(APITestCase):
    def setUp(self):
        self.user = User.objects.create(name="Test1", dni="09876543210")
        self.url = reverse("users-list")
        self.detail_url = reverse("users-detail", kwargs={"pk": self.user.pk})
        self.data = {"name": "Test2", "dni": "09876543211"}

    def test_post(self):
        response = self.client.post(self.url, self.data, format="json")

        self.assertEqual(response.status_code, 201)
        created_user = User.objects.get(dni=self.data["dni"])
        self.assertEqual(response.json(), {"id": created_user.pk, **self.data})
        self.assertEqual(User.objects.count(), 2)

    def test_get_list(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(
            response.json(),
            [{"id": self.user.pk, "name": self.user.name, "dni": self.user.dni}],
        )

    def test_get(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"id": self.user.pk, "name": self.user.name, "dni": self.user.dni},
        )

    def test_duplicate_user_is_rejected(self):
        response = self.client.post(
            self.url,
            {"name": "Duplicate", "dni": self.user.dni},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"detail": "User already exists"})
        self.assertEqual(User.objects.count(), 1)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, "Test1")

    def test_nonexistent_user_returns_404(self):
        url = reverse("users-detail", kwargs={"pk": self.user.pk + 1})
        response = self.client.get(url)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Not found."})

    def test_put_updates_user(self):
        response = self.client.put(self.detail_url, self.data, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"id": self.user.pk, **self.data})
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, self.data["name"])
        self.assertEqual(self.user.dni, self.data["dni"])

    def test_patch_preserves_omitted_fields(self):
        response = self.client.patch(
            self.detail_url, {"name": "Updated"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, "Updated")
        self.assertEqual(self.user.dni, "09876543210")

    def test_delete_removes_user(self):
        response = self.client.delete(self.detail_url)

        self.assertEqual(response.status_code, 204)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
