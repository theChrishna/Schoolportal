"""
The first run of a new portal (docs/first-run.md): "Let's set up your organisation", the setup checklist, and
"Add a person" on the Access page, up to a new chairman's and head's first sign-in with the forced password change.
"""

import re

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import AuditEvent, Group, Institute, Membership
from apps.core.roles import Role
from apps.core.tests.helpers import grant, make_group, make_institute, make_user

BLANK_FULL = override_settings(BLANK_MODE=True, PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=[])
WELCOME = {"organisation-name": "Sunrise Education Trust", "organisation-slug": "",
           "institute-name": "Sunrise Degree College", "institute-code": "sdc"}


class PlatformAdminCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.platform = make_user("platform@example.test")
        grant(cls.platform, Role.PLATFORM_ADMIN)

    def setUp(self):
        self.client.force_login(self.platform)


class WelcomeTests(PlatformAdminCase):
    def test_a_new_portal_leads_the_platform_admin_to_the_welcome_page(self):
        for name in ("home", "core:data_tools", "core:access_list", "core:access_grant", "core:access_add_person"):
            with self.subTest(name):
                self.assertRedirects(self.client.get(reverse(name)), reverse("core:welcome"))
        response = self.client.get(reverse("core:welcome"))
        self.assertContains(response, "set up your organisation")
        self.assertContains(response, "Your first institute")
        self.assertNotContains(response, 'id="blank-mode-warning"')

    def test_other_people_never_see_the_welcome_page(self):
        nobody = make_user("nobody@example.test")
        self.client.force_login(nobody)
        self.assertEqual(self.client.get(reverse("core:welcome")).status_code, 403)
        self.assertContains(self.client.get(reverse("home")), "No institute yet")

    def test_makes_the_group_and_first_institute_but_never_a_demo_group_outside_blank_mode(self):
        response = self.client.post(reverse("core:welcome"), WELCOME)
        group, institute = Group.objects.get(), Institute.objects.get()
        self.assertEqual((group.name, group.slug, group.is_demo), ("Sunrise Education Trust", "sunrise-education-trust", False))
        self.assertEqual((institute.name, institute.code, institute.group), ("Sunrise Degree College", "SDC", group))
        self.assertEqual(set(AuditEvent.objects.filter(action__in=["group_created", "institute_created"])
                             .values_list("action", flat=True)), {"group_created", "institute_created"})
        # Without full access the platform admin cannot set the institute up: next, the people who will.
        self.assertRedirects(response, reverse("core:access_add_person"))

    @BLANK_FULL
    def test_in_blank_mode_the_group_is_a_demo_group_and_the_checklist_opens(self):
        self.assertContains(self.client.get(reverse("core:welcome")), 'id="blank-mode-warning"')
        response = self.client.post(reverse("core:welcome"), {**WELCOME, "organisation-slug": "sunrise"})
        self.assertTrue(Group.objects.get(slug="sunrise").is_demo)
        self.assertRedirects(response, reverse("core:checklist"))
        page = self.client.get(reverse("core:checklist"))
        self.assertContains(page, "0 of 12 steps done")
        self.assertContains(page, 'id="blank-mode-warning"')
        self.assertContains(page, "Sunrise Degree College")

    @override_settings(BLANK_MODE=True, PLATFORM_ADMIN_FULL_ACCESS=False)
    def test_blank_mode_without_full_access_still_marks_the_group_but_leads_to_access(self):
        response = self.client.post(reverse("core:welcome"), WELCOME)
        self.assertTrue(Group.objects.get().is_demo)
        self.assertRedirects(response, reverse("core:access_add_person"))

    def test_runs_only_once(self):
        self.client.post(reverse("core:welcome"), WELCOME)
        self.client.post(reverse("core:welcome"), {**WELCOME, "organisation-slug": "second"})
        self.assertEqual(Group.objects.count(), 1)
        self.assertRedirects(self.client.get(reverse("core:welcome")), reverse("home"), fetch_redirect_response=False)

    def test_missing_answers_are_explained_and_nothing_is_made(self):
        response = self.client.post(reverse("core:welcome"), {"organisation-name": "", "institute-name": "",
                                                              "institute-code": ""})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "field-error", count=3)
        self.assertFalse(Group.objects.exists())


class ChecklistTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.group = make_group("sunrise")
        cls.institute = make_institute(cls.group, "SDC")
        cls.head = make_user("head@example.test")
        grant(cls.head, Role.INSTITUTE_HEAD, institute=cls.institute)
        cls.accountant = make_user("accountant@example.test")
        grant(cls.accountant, Role.ACCOUNTANT, institute=cls.institute)
        cls.chairman = make_user("chairman@example.test")
        grant(cls.chairman, Role.CHAIRMAN, group=cls.group)

    def test_steps_turn_done_as_the_institute_is_set_up(self):
        from apps.core.tenancy import tenant_scope
        from apps.core.tests.helpers import school_class, school_year

        self.client.force_login(self.head)
        page = self.client.get(reverse("core:checklist"))
        self.assertContains(page, "1 of 12 steps done")  # the head has access: "People with access" is done
        self.assertContains(page, "First add the academic year and the classes.")
        with tenant_scope(self.institute):
            school_year("2026-27")
            school_class("BA Year 1", "A")
        page = self.client.get(reverse("core:checklist"))
        self.assertContains(page, "3 of 12 steps done")
        self.assertNotContains(page, "First add the academic year")
        self.assertContains(page, f'href="{reverse("fees:setup")}"')

    def test_the_head_and_chairman_see_it_on_home_and_setup_until_it_is_done(self):
        for person in (self.head, self.chairman):
            self.client.force_login(person)
            for name in ("home", "core:data_tools"):
                with self.subTest(person=person.email, page=name):
                    self.assertContains(self.client.get(reverse(name)), 'id="setup-checklist-box"')

    def test_office_staff_do_not_get_the_checklist(self):
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.get(reverse("core:checklist")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), 'id="setup-checklist-box"')


class AddPersonTests(PlatformAdminCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.group = make_group("sunrise")
        cls.institute = make_institute(cls.group, "SDC")

    def add(self, **fields):
        data = {"name": "Ravi Kumar Sharma", "email": "Ravi@Example.test", "role": Role.CHAIRMAN,
                "scope": f"g:{self.group.pk}", **fields}
        return self.client.post(reverse("core:access_add_person"), data)

    def test_adds_the_sign_in_and_role_and_shows_the_password_once(self):
        response = self.add()
        self.assertEqual(response.status_code, 200)
        password = re.search(r'id="temporary-password">([^<]+)<', response.content.decode()).group(1)
        self.assertRegex(password, r"^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$")
        self.assertIn("no-cache", response["Cache-Control"])
        person = Membership.objects.get(role=Role.CHAIRMAN).user
        self.assertEqual((person.email, person.first_name, person.last_name), ("ravi@example.test", "Ravi", "Kumar Sharma"))
        self.assertTrue(person.check_password(password))
        self.assertTrue(person.must_change_password)
        actions = AuditEvent.objects.values_list("action", flat=True)
        self.assertIn("person_added", actions)
        self.assertIn("access_granted", actions)
        self.assertFalse(AuditEvent.objects.filter(changes__icontains=password).exists())  # never logged

    def test_an_existing_email_and_a_wrong_place_are_refused(self):
        make_user("ravi@example.test")
        self.assertContains(self.add(), "Someone can already sign in with this email address")
        response = self.add(email="head@example.test", role=Role.INSTITUTE_HEAD, scope=f"g:{self.group.pk}")
        self.assertContains(response, "This role is for one institute")
        self.assertEqual(Membership.objects.exclude(role=Role.PLATFORM_ADMIN).count(), 0)

    def test_only_the_platform_admin_adds_people(self):
        chairman = make_user("chairman@example.test")
        grant(chairman, Role.CHAIRMAN, group=self.group)
        self.client.force_login(chairman)
        self.assertEqual(self.client.get(reverse("core:access_add_person")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("core:access_list")), reverse("core:access_add_person"))

    def test_the_access_page_offers_add_a_person(self):
        self.assertContains(self.client.get(reverse("core:access_list")), reverse("core:access_add_person"))


class FirstSignInTests(PlatformAdminCase):
    """The platform admin adds the first chairman and head; each signs in, must choose a password, then works."""

    def test_new_chairman_and_head_sign_in_for_the_first_time(self):
        self.client.post(reverse("core:welcome"), WELCOME)
        group, institute = Group.objects.get(), Institute.objects.get()
        passwords = {}
        for email, role, scope in (("chairman@example.test", Role.CHAIRMAN, f"g:{group.pk}"),
                                   ("head@example.test", Role.INSTITUTE_HEAD, f"i:{institute.pk}")):
            response = self.client.post(reverse("core:access_add_person"),
                                        {"name": "Fake Person", "email": email, "role": role, "scope": scope})
            passwords[email] = re.search(r'id="temporary-password">([^<]+)<', response.content.decode()).group(1)
        self.client.logout()

        for email, temporary in passwords.items():
            with self.subTest(email):
                self.client.post(reverse("accounts:login"), {"username": email, "password": temporary})
                response = self.client.get(reverse("home"), follow=True)
                self.assertEqual(response.request["PATH_INFO"], reverse("accounts:change_password"))
                own = "fake-Own-choice-7351"
                self.client.post(reverse("accounts:change_password"), {
                    "old_password": temporary, "new_password1": own, "new_password2": own})
                home = self.client.get(reverse("home"))
                self.assertContains(home, "Sunrise Degree College")
                self.assertContains(home, 'id="setup-checklist-box"')
                self.assertEqual(self.client.get(reverse("core:checklist")).status_code, 200)
                self.client.logout()
                self.assertTrue(self.client.login(username=email, password=own))
                self.client.logout()
