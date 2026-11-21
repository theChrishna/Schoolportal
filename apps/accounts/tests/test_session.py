import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.session import LAST_SEEN_AT, SIGNED_IN_AT

User = get_user_model()
PASSWORD = "fake-Pass-for-tests-42"


class SessionTimeLimitTests(TestCase):
    def setUp(self):
        User.objects.create_user(email="clerk@example.test", password=PASSWORD)
        self.client.post(reverse("accounts:login"), {"username": "clerk@example.test", "password": PASSWORD})

    def shift(self, **seconds_ago):
        session = self.client.session
        now = int(time.time())
        for key, ago in seconds_ago.items():
            session[key] = now - ago
        session.save()

    def test_signed_in_time_is_recorded(self):
        self.assertIn(SIGNED_IN_AT, self.client.session)

    def test_still_signed_in_after_one_hour_without_activity(self):
        self.shift(last_seen_at=3600)
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_signed_out_after_two_hours_without_activity(self):
        self.shift(**{LAST_SEEN_AT: 2 * 3600 + 5})
        response = self.client.get(reverse("home"), follow=True)
        self.assertContains(response, "the portal was not used for 2 hours")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_signed_out_after_twelve_hours_even_when_active(self):
        self.shift(**{SIGNED_IN_AT: 12 * 3600 + 5, LAST_SEEN_AT: 10})
        response = self.client.get(reverse("home"), follow=True)
        self.assertContains(response, "everyone is signed out after 12 hours")
        self.assertNotIn("_auth_user_id", self.client.session)
