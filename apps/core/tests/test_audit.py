from django.test import TestCase
from django.urls import reverse

from apps.core import audit
from apps.core.models import AuditEvent

from .helpers import PASSWORD, make_user


class AuditLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user("clerk@example.test")

    def test_login_logout_and_failed_login_are_recorded(self):
        login = reverse("accounts:login")
        self.client.post(login, {"username": "clerk@example.test", "password": "wrong"})
        self.client.post(login, {"username": "clerk@example.test", "password": PASSWORD})
        self.client.post(reverse("accounts:logout"))

        actions = list(AuditEvent.objects.order_by("id").values_list("action", "actor_email"))
        self.assertEqual(
            actions,
            [
                ("login_failed", "clerk@example.test"),
                ("login", "clerk@example.test"),
                ("logout", "clerk@example.test"),
            ],
        )
        self.assertIsNone(AuditEvent.objects.get(action="login_failed").actor)

    def test_entries_cannot_be_edited_or_deleted(self):
        event = audit.record("test_action", actor=self.user, institute=None)
        event.action = "changed"
        with self.assertRaises(PermissionError):
            event.save()
        with self.assertRaises(PermissionError):
            event.delete()
        with self.assertRaises(PermissionError):
            AuditEvent.objects.update(action="changed")
        with self.assertRaises(PermissionError):
            AuditEvent.objects.all().delete()
