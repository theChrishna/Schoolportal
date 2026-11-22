import io
import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent

User = get_user_model()
OLD = "fake-Old-pass-4821"
NEW = "fake-New-pass-9375"


class ChangeMyPasswordTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="clerk@example.test", password=OLD)
        self.client.force_login(self.user)

    def change(self, old=OLD, new=NEW, again=NEW):
        return self.client.post(reverse("accounts:change_password"),
                                {"old_password": old, "new_password1": new, "new_password2": again})

    def test_person_changes_own_password_and_stays_signed_in(self):
        self.assertContains(self.client.get(reverse("home")), "Change my password")
        response = self.change()
        self.assertRedirects(response, reverse("home"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))
        self.assertFalse(self.user.must_change_password)  # chose it themselves
        self.assertIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditEvent.objects.filter(action="password_changed", actor=self.user).exists())

    def test_plain_errors(self):
        self.assertContains(self.change(old="wrong"), "Your current password is not right.")
        self.assertContains(self.change(again="something-else-1"), "The two new passwords are not the same.")


class AdministratorSetPasswordTests(TestCase):
    def test_password_set_by_administrator_must_be_changed_at_next_sign_in(self):
        user = User.objects.create_user(email="clerk@example.test", password=OLD)
        self.assertFalse(user.must_change_password)

        # What `manage.py changepassword` and the admin password form do:
        user = User.objects.get(pk=user.pk)
        user.set_password("fake-Admin-set-111")
        user.save()
        self.assertTrue(User.objects.get(pk=user.pk).must_change_password)

        self.client.post(reverse("accounts:login"), {"username": "clerk@example.test", "password": "fake-Admin-set-111"})
        response = self.client.get(reverse("students:list"), follow=True)
        self.assertEqual(response.request["PATH_INFO"], reverse("accounts:change_password"))
        self.assertContains(response, "Please choose your own password before you continue.")

        self.client.post(reverse("accounts:change_password"), {
            "old_password": "fake-Admin-set-111", "new_password1": NEW, "new_password2": NEW})
        self.assertFalse(User.objects.get(pk=user.pk).must_change_password)
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_createsuperuser_must_change_but_seed_style_update_does_not(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_PASSWORD": OLD}):
            call_command("createsuperuser", interactive=False, email="admin@example.test", stdout=io.StringIO())
        self.assertTrue(User.objects.get(email="admin@example.test").must_change_password)

        seeded = User.objects.get(email="admin@example.test")
        seeded.set_password("fake-Seed-pass-222")
        seeded.must_change_password = False
        seeded._skip_forced_change = True  # what the seed commands do
        seeded.save()
        self.assertFalse(User.objects.get(pk=seeded.pk).must_change_password)
