"""`manage.py create_platform_admin`: the first sign-in of a new portal, and nothing else (docs/first-run.md)."""

from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core import access
from apps.core.models import AuditEvent, Group, Institute, Membership
from apps.core.roles import Role
from apps.core.tests.helpers import make_user

GOOD = "fake-Admin-pass-4821"


def run(*args, passwords=(GOOD, GOOD)):
    out, err = StringIO(), StringIO()
    with mock.patch("getpass.getpass", side_effect=list(passwords)):
        call_command("create_platform_admin", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class CreatePlatformAdminTests(TestCase):
    def test_creates_one_platform_admin_and_nothing_else(self):
        out, _err = run("Admin@Example.test", "--name", "Asha")
        user = get_user_model().objects.get()
        self.assertEqual((user.email, user.first_name), ("admin@example.test", "Asha"))
        self.assertTrue(user.check_password(GOOD))
        self.assertFalse(user.must_change_password)  # they typed it themselves
        self.assertTrue(access.is_platform_admin(user))
        self.assertEqual(Membership.objects.count(), 1)
        self.assertFalse(Group.objects.exists())
        self.assertFalse(Institute.objects.exists())
        self.assertTrue(AuditEvent.objects.filter(action="access_granted").exists())
        self.assertIn("Nothing else was created", out)

    def test_an_email_that_exists_is_refused(self):
        make_user("admin@example.test")
        with self.assertRaisesMessage(CommandError, "already sign in"):
            run("ADMIN@example.test")
        self.assertFalse(Membership.objects.exists())

    def test_passwords_must_match_and_be_strong(self):
        _out, err = run("admin@example.test", passwords=(GOOD, "different", "short", "short", GOOD, GOOD))
        self.assertIn("not the same", err)
        self.assertIn("too short", err)
        self.assertTrue(get_user_model().objects.get().check_password(GOOD))

    def test_three_wrong_tries_create_nothing(self):
        with self.assertRaisesMessage(CommandError, "nothing was created"):
            run("admin@example.test", passwords=("a", "b") * 3)
        self.assertFalse(get_user_model().objects.exists())
