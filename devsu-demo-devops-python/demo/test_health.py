from unittest.mock import patch

from django.db import DatabaseError, InterfaceError, OperationalError, connections
from django.test import SimpleTestCase, TestCase
from django.urls import reverse


class LivenessTests(SimpleTestCase):
    def test_live_responds_without_database_access(self):
        response = self.client.get(reverse("health-live"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_live_still_responds_when_database_is_unavailable(self):
        with patch.object(
            connections["default"],
            "cursor",
            side_effect=OperationalError("private database connection details"),
        ) as cursor:
            response = self.client.get(reverse("health-live"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        cursor.assert_not_called()

    def test_live_response_cannot_be_cached(self):
        response = self.client.get(reverse("health-live"))

        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("no-cache", response.headers["Cache-Control"])

    def test_health_endpoints_reject_writes_without_database_access(self):
        for name in ("health-live", "health-ready"):
            with self.subTest(endpoint=name):
                response = self.client.post(reverse(name))
                self.assertEqual(response.status_code, 405)

    def test_live_accepts_head(self):
        response = self.client.head(reverse("health-live"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")


class ReadinessTests(TestCase):
    def test_ready_executes_a_database_query(self):
        with self.assertNumQueries(1):
            response = self.client.get(reverse("health-ready"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_ready_returns_503_when_database_connection_fails(self):
        with patch.object(
            connections["default"],
            "cursor",
            side_effect=OperationalError("private database connection details"),
        ):
            response = self.client.get(reverse("health-ready"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})
        self.assertNotContains(response, "private", status_code=503)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_ready_returns_503_when_database_query_fails(self):
        with patch.object(connections["default"], "cursor") as cursor:
            execute = cursor.return_value.__enter__.return_value.execute
            execute.side_effect = DatabaseError("private query details")
            response = self.client.get(reverse("health-ready"))

        execute.assert_called_once_with("SELECT 1")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})
        self.assertNotContains(response, "private", status_code=503)

    def test_ready_returns_503_when_database_interface_fails(self):
        with patch.object(
            connections["default"],
            "cursor",
            side_effect=InterfaceError("private connection interface details"),
        ):
            response = self.client.get(reverse("health-ready"))

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})
        self.assertNotContains(response, "private", status_code=503)

    def test_ready_response_cannot_be_cached(self):
        response = self.client.get(reverse("health-ready"))

        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("no-cache", response.headers["Cache-Control"])

    def test_ready_accepts_head(self):
        with self.assertNumQueries(1):
            response = self.client.head(reverse("health-ready"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")
