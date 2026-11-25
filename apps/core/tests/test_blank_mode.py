"""
Blank mode (PORTAL_MODE=blank, docs/first-run.md): a separate empty database for testing the first run.

Its guards: never without DEBUG; the database mark must fit the mode; seed commands never fill the blank copy;
the mark "blank" only on an empty "..._blank" database in blank mode. And in blank mode only, full access covers
every demo group without naming it, and Setup warns that this is a test copy.
"""

from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.core import access, blank_mode
from apps.core.models import DatabaseMark, Group
from apps.core.roles import Role
from apps.core.tests.helpers import grant, make_group, make_institute, make_user
from config import portal_mode

BLANK = override_settings(BLANK_MODE=True)
DEMO = override_settings(BLANK_MODE=False)


class PortalModeSettingTests(SimpleTestCase):
    """config/portal_mode.py: which database and bucket each mode uses."""

    def test_demo_mode_changes_nothing(self):
        self.assertEqual(portal_mode.resolve("demo", debug=True, database_name="institute", bucket="docs"),
                         (False, "institute", "docs"))
        self.assertEqual(portal_mode.resolve("", debug=False, database_name="institute", bucket="docs"),
                         (False, "institute", "docs"))

    def test_blank_mode_uses_its_own_database_and_bucket(self):
        self.assertEqual(portal_mode.resolve(" Blank ", debug=True, database_name="institute", bucket="docs"),
                         (True, "institute_blank", "docs-blank"))

    def test_blank_mode_refuses_to_start_without_debug(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "development only"):
            portal_mode.resolve("blank", debug=False, database_name="institute", bucket="docs")

    def test_an_unknown_mode_refuses_to_start(self):
        with self.assertRaises(ImproperlyConfigured):
            portal_mode.resolve("empty", debug=True, database_name="institute", bucket="docs")


class DatabaseMarkTests(TestCase):
    def mark(self, kind):
        DatabaseMark.objects.update_or_create(pk=1, defaults={"kind": kind})

    def test_an_unmarked_database_is_allowed_in_both_modes(self):
        with DEMO:
            self.assertIsNone(blank_mode.mark_problem())
        with BLANK:
            self.assertIsNone(blank_mode.mark_problem())

    def test_blank_mode_never_opens_the_demo_data(self):
        self.mark("demo")
        with BLANK:
            self.assertIn("marked as the demo data", blank_mode.mark_problem())
        with DEMO:
            self.assertIsNone(blank_mode.mark_problem())

    def test_demo_mode_never_opens_the_blank_copy(self):
        self.mark("blank")
        with DEMO:
            self.assertIn("marked as the blank copy", blank_mode.mark_problem())
        with BLANK:
            self.assertIsNone(blank_mode.mark_problem())

    def test_the_startup_check_reports_a_wrong_mark(self):
        self.mark("blank")
        with DEMO, override_settings(TESTING=False):
            errors = blank_mode.check_database_mark()
        self.assertEqual([e.id for e in errors], ["core.E002"])

    def _blank_database_named(self, name):
        return mock.patch.dict("apps.core.blank_mode.connection.settings_dict", {"NAME": name})

    def test_only_blank_mode_marks_an_empty_blank_database(self):
        with DEMO, self._blank_database_named("test_institute_blank"), self.assertRaisesMessage(CommandError, "only blank mode"):
            call_command("mark_database", "blank")
        with BLANK, self._blank_database_named("test_institute"), self.assertRaisesMessage(CommandError, "_blank"):
            call_command("mark_database", "blank")
        with BLANK, self._blank_database_named("test_institute_blank"):
            call_command("mark_database", "blank", stdout=mock.Mock())
        self.assertEqual(blank_mode.database_mark(), "blank")

    def test_a_database_with_groups_is_never_marked_blank(self):
        make_group("demo")
        with BLANK, self._blank_database_named("test_institute_blank"), self.assertRaisesMessage(CommandError, "not blank"):
            call_command("mark_database", "blank")
        self.assertIsNone(blank_mode.database_mark())

    def test_blank_mode_never_marks_a_database_as_the_demo_data(self):
        with BLANK, self.assertRaisesMessage(CommandError, "never marks"):
            call_command("mark_database", "demo")


@override_settings(DEBUG=True)
class SeedCommandsTests(TestCase):
    SEEDS = ("seed_dev_data", "seed_dev_students", "seed_dev_documents", "seed_dev_admissions",
             "seed_dev_scholarships")

    def test_seed_commands_refuse_in_blank_mode(self):
        for name in self.SEEDS:
            with self.subTest(name), BLANK, self.assertRaisesMessage(CommandError, "blank database"):
                call_command(name)
        self.assertFalse(Group.objects.exists())

    def test_seed_commands_refuse_on_a_database_marked_blank(self):
        DatabaseMark.objects.create(kind="blank")
        for name in self.SEEDS:
            with self.subTest(name), DEMO, self.assertRaisesMessage(CommandError, "blank database"):
                call_command(name)

    @mock.patch.dict("os.environ", {"DEV_SEED_PASSWORD": "fake-seed-password-123"})
    def test_seed_dev_data_marks_the_demo_database(self):
        with mock.patch("django.core.management.call_command"), mock.patch(
                "apps.core.management.commands.seed_dev_data.call_command"):
            call_command("seed_dev_data", stdout=mock.Mock())
        self.assertEqual(blank_mode.database_mark(), "demo")


class FullAccessInBlankModeTests(TestCase):
    """Blank mode only: full access covers every demo group, without naming it in PLATFORM_ADMIN_FULL_ACCESS_GROUPS."""

    @classmethod
    def setUpTestData(cls):
        cls.made_here = make_group("sunrise")  # a short name nobody wrote in .env
        Group.objects.filter(pk=cls.made_here.pk).update(is_demo=True)
        cls.real = make_group("real")  # not marked as demo
        cls.inst = make_institute(cls.made_here, "S")
        make_institute(cls.real, "R")
        cls.platform = make_user("platform@example.test")
        grant(cls.platform, Role.PLATFORM_ADMIN)

    def groups(self):
        return [g.slug for g in access.full_access_groups(self.platform)]

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=[])
    def test_blank_mode_covers_every_demo_group(self):
        with BLANK:
            self.assertEqual(self.groups(), ["sunrise"])
            self.assertTrue(access.in_full_access_mode(self.platform))
            self.assertTrue(access.full_access_at(self.platform, self.inst))

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])
    def test_demo_mode_still_needs_the_name(self):
        with DEMO:
            self.assertEqual(self.groups(), [])
            self.assertFalse(access.in_full_access_mode(self.platform))

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=False, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=[])
    def test_blank_mode_follows_the_full_access_setting(self):
        with BLANK:
            self.assertEqual(self.groups(), [])

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=[])
    def test_no_warning_about_missing_names_in_blank_mode(self):
        from apps.core.full_access import setting_problems

        with BLANK, override_settings(DEBUG=True):
            self.assertEqual(setting_problems(), [])
        with DEMO, override_settings(DEBUG=True):
            self.assertEqual(len(setting_problems()), 1)


class SetupWarningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_group("first")
        cls.platform = make_user("platform@example.test")
        grant(cls.platform, Role.PLATFORM_ADMIN)

    def test_setup_says_this_is_a_test_copy_only_in_blank_mode(self):
        self.client.force_login(self.platform)
        with BLANK:
            self.assertContains(self.client.get(reverse("core:data_tools")), 'id="blank-mode-warning"')
        with DEMO:
            self.assertNotContains(self.client.get(reverse("core:data_tools")), 'id="blank-mode-warning"')
