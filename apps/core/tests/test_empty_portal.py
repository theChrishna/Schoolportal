"""
Every page opens with no data, for every role (docs/first-run.md).

The pages are read from Django's own URL list, so a page added later is tested too. Each page is opened at each
stage of an empty portal: no group at all; a group with no institute; a group and an institute with nothing else;
then a current academic year; then classes and sections (still no fee structure, students, staff or money).

A page passes when it answers with a page, a redirect, "not allowed" or "not found". A server error fails.
Pages that need a record (an address with a number in it) are opened with a number that does not exist and must
answer "not found", never an error. List pages are also asked once as a live request (HTMX).
"""

import re
import traceback

from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver

from apps.core.models import Group
from apps.core.roles import Role
from apps.core.tests.helpers import grant, make_group, make_institute, make_user

OK_STATUSES = {200, 301, 302, 400, 403, 404, 405}
SKIP_PREFIXES = ("admin/",)  # the Django admin is not part of the portal (docs/LOCK-LATER.md)
MISSING_ID = "987654"
LIVE = {"HTTP_HX_REQUEST": "true"}


def _walk(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern)


def portal_paths(records=None):
    """
    Every portal address, with made-up values in place of the parts that name a record.
    `records` maps an address beginning to a real record number, used instead of the made-up one for the first
    number in addresses that start that way (e.g. {"students/": 7} opens student 7's pages).
    """
    paths = []
    for pattern in _walk(get_resolver().url_patterns):
        if pattern.startswith(SKIP_PREFIXES) or pattern.startswith("^"):
            continue
        for start, pk in (records or {}).items():
            if pattern.startswith(start):
                pattern = re.sub(r"<int:\w+>", str(pk), pattern, count=1)
                break
        path = re.sub(r"<int:\w+>", MISSING_ID, pattern)
        path = re.sub(r"<(?:str|slug|path):\w+>", "nope", path)
        paths.append("/" + path)
    return sorted(set(paths))


class EmptyPortalBase(TestCase):
    records = None  # see portal_paths()

    def sweep(self, users, label):
        """Open every page as each person. Returns the problems found, in plain lines."""
        problems = []
        paths = portal_paths(self.records)
        for who, user in users.items():
            self.client.force_login(user)
            for path in paths:
                for live in (False, True):
                    try:
                        response = self.client.get(path, **(LIVE if live else {}))
                    except Exception as error:  # noqa: BLE001  (every error is reported, not only the first)
                        frames = [f for f in traceback.extract_tb(error.__traceback__) if "/apps/" in f.filename]
                        where = f" at {frames[-1].filename.split('/app/')[-1]}:{frames[-1].lineno}" if frames else ""
                        problems.append(f"{label} | {who} | {path}{' (live)' if live else ''} | "
                                        f"{type(error).__name__}: {str(error)[:160]}{where}")
                        break
                    if response.status_code not in OK_STATUSES:
                        problems.append(f"{label} | {who} | {path}{' (live)' if live else ''} | "
                                        f"status {response.status_code}")
                        break
                    if live or response.status_code != 200:
                        break  # the live request is only worth asking of a page that opened
            self.client.logout()
        return problems

    def assertNoProblems(self, problems):
        self.assertEqual(problems, [], f"{len(problems)} pages failed:\n" + "\n".join(problems))


class NoGroupTests(EmptyPortalBase):
    """A brand new portal: one platform admin, and someone with a sign-in but no role."""

    def test_every_page_opens_with_no_group(self):
        platform = make_user("platform@example.test")
        grant(platform, Role.PLATFORM_ADMIN)
        nobody = make_user("nobody@example.test")
        self.assertNoProblems(self.sweep({"platform admin": platform, "no role": nobody}, "no group"))

    @override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["first"])
    def test_every_page_opens_with_a_group_but_no_institute(self):
        group = make_group("first")
        Group.objects.filter(pk=group.pk).update(is_demo=True)
        platform = make_user("platform@example.test")
        grant(platform, Role.PLATFORM_ADMIN)
        chairman = make_user("chairman@example.test")
        grant(chairman, Role.CHAIRMAN, group=group)
        self.assertNoProblems(self.sweep({"platform admin (full access)": platform, "chairman": chairman},
                                         "group, no institute"))


class EmptyInstituteTests(EmptyPortalBase):
    """A group and one institute, then a year, then classes: each role opens every page at each stage."""

    @classmethod
    def setUpTestData(cls):
        cls.group = make_group("first")
        Group.objects.filter(pk=cls.group.pk).update(is_demo=True)
        cls.institute = make_institute(cls.group, "F")
        cls.platform = make_user("platform@example.test")
        grant(cls.platform, Role.PLATFORM_ADMIN)
        cls.chairman = make_user("chairman@example.test")
        grant(cls.chairman, Role.CHAIRMAN, group=cls.group)
        cls.people = {"platform admin": cls.platform, "chairman": cls.chairman}
        for role in (Role.INSTITUTE_HEAD, Role.ACCOUNTANT, Role.HR, Role.REGISTRAR, Role.CASHIER):
            user = make_user(f"{role.value}@example.test")
            grant(user, role, institute=cls.institute)
            cls.people[str(role.label)] = user
        cls.people["no role"] = make_user("nobody@example.test")

    def sweep_all(self, label):
        problems = self.sweep(self.people, label)
        with override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["first"]):
            problems += self.sweep({"platform admin (full access)": self.platform}, label)
        return problems

    def add_year(self):
        from apps.core.tenancy import tenant_scope
        from apps.core.tests.helpers import school_year

        with tenant_scope(self.institute):
            school_year("2026-27")

    def add_classes(self):
        from apps.core.tenancy import tenant_scope
        from apps.core.tests.helpers import school_class

        with tenant_scope(self.institute):
            school_class("BA Year 1", "A")
            school_class("BA Year 2")

    def test_every_page_opens_in_an_empty_institute(self):
        self.assertNoProblems(self.sweep_all("institute only"))

    def test_every_page_opens_with_only_a_year(self):
        self.add_year()
        self.assertNoProblems(self.sweep_all("year only"))

    def test_every_page_opens_with_a_year_and_classes(self):
        self.add_year()
        self.add_classes()
        self.assertNoProblems(self.sweep_all("year and classes"))

    def test_every_page_opens_with_classes_but_no_year(self):
        self.add_classes()
        self.assertNoProblems(self.sweep_all("classes, no year"))

    def test_record_pages_open_before_the_rest_of_setup(self):
        """
        A student and a staff member exist (moved in early), but there is no fee structure, money account,
        document type, working week, kind of leave or leave year: their own pages still open.
        """
        import datetime

        from apps.core.tenancy import tenant_scope
        from apps.core.tests.helpers import make_student
        from apps.staff.models import StaffMember

        self.add_year()
        with tenant_scope(self.institute):
            student = make_student(admission_number="F-1", full_name="Fake Student", class_name="BA Year 1",
                                   section="A")
            staff = StaffMember.objects.create(staff_number="S-1", full_name="Fake Staff",
                                               joining_date=datetime.date(2026, 6, 1))
        self.records = {
            "students/": student.pk, "fees/student/": student.pk, "money/collect/": student.pk,
            "money/student/": student.pk, "staff/<int:pk>": staff.pk,
        }
        self.assertNoProblems(self.sweep_all("a student and a staff member, no other setup"))


# --- Empty lists say so, and offer the one next action ---------------------------------------------------------------

NOTHING_YET = 'data-empty="nothing-yet"'
NO_MATCH = 'data-empty="no-match"'

# (page, who opens it, the address of the next action they should be offered, or None when it is not theirs).
# Opened in an institute with a current year and classes, and nothing else.
EMPTY_LISTS = [
    ("students:list", "head", "students:create"),
    ("students:list", "registrar", "students:create"),
    ("students:list", "accountant", None),
    ("finance:collect_search", "cashier", None),
    ("finance:collect_search", "head", "students:create"),
    ("fees:due", "head", "fees:setup"),
    ("fees:due", "accountant", None),
    ("fees:concessions", "head", None),
    ("fees:agreed_list", "head", "students:create"),
    ("fees:agreed_list", "accountant", None),
    ("finance:collections", "cashier", "finance:collect_search"),
    ("finance:collections", "head", "finance:collect_search"),
    ("finance:today", "accountant", "finance:collect_search"),
    ("finance:cheques", "accountant", "finance:collect_search"),
    ("finance:refunds", "head", "finance:collect_search"),
    ("finance:hand_over", "cashier", "finance:collect_search"),
    ("finance:cash_closes", "accountant", "finance:collect_search"),
    ("finance:deposit", "accountant", "finance:collect_search"),
    ("staff:list", "hr", "staff:create"),
    ("staff:list", "head", "staff:create"),
    ("staff:attendance", "hr", "staff:create"),
    ("staff:attendance_month", "head", "staff:create"),
    ("staff:leave_list", "head", "staff:create"),
    ("scholarships:list", "head", "scholarships:scheme_create"),
    ("scholarships:list", "accountant", None),
    ("scholarships:schemes", "head", "scholarships:scheme_create"),
    ("scholarships:pay_back", "head", None),
    ("exams:list", "head", "exams:create"),
    ("documents:missing", "head", "documents:types"),
    ("documents:missing", "registrar", None),
    ("dashboards:money", "head", "finance:collect_search"),
    ("dashboards:students", "head", "students:create"),
    ("dashboards:scholarships", "head", "scholarships:list"),
    ("dashboards:combined", "chairman", None),
]


class EmptyStateTests(TestCase):
    """Each list with nothing in it says why in one sentence and offers the next step to those who may take it."""

    @classmethod
    def setUpTestData(cls):
        cls.group = make_group("first")
        cls.institute = make_institute(cls.group, "F")
        cls.people = {}
        for key, role in (("head", Role.INSTITUTE_HEAD), ("accountant", Role.ACCOUNTANT), ("hr", Role.HR),
                          ("registrar", Role.REGISTRAR), ("cashier", Role.CASHIER)):
            cls.people[key] = make_user(f"{key}@example.test")
            grant(cls.people[key], role, institute=cls.institute)
        cls.people["chairman"] = make_user("chairman@example.test")
        grant(cls.people["chairman"], Role.CHAIRMAN, group=cls.group)

    def scope(self):
        from apps.core.tenancy import tenant_scope

        return tenant_scope(self.institute)

    def add_year_and_classes(self):
        from apps.core.tests.helpers import school_class, school_year

        with self.scope():
            school_year("2026-27")
            school_class("BA Year 1", "A")

    def open(self, name, who, query=""):
        from django.urls import reverse

        self.client.force_login(self.people[who])
        response = self.client.get(reverse(name) + query)
        self.assertEqual(response.status_code, 200, f"{name} as {who}")
        return response

    def test_each_empty_list_says_so_and_offers_the_next_step(self):
        from django.urls import reverse

        self.add_year_and_classes()
        for name, who, action in EMPTY_LISTS:
            with self.subTest(page=name, who=who):
                response = self.open(name, who)
                self.assertContains(response, NOTHING_YET)
                self.assertNotContains(response, NO_MATCH)
                self.assertNotRegex(response.content.decode(), r'id="result-count"[^>]*>\s*0 ')  # no "0 found" line
                box = response.content.decode().split(NOTHING_YET, 1)[1].split("</div>", 1)[0]
                if action:
                    self.assertIn(f'href="{reverse(action)}"', box)
                else:
                    self.assertNotIn("<a ", box)  # nothing to offer someone who may not do it

    def test_fees_and_late_fines_before_the_year_and_the_rule(self):
        from django.urls import reverse

        page = self.open("fees:due", "head")
        self.assertContains(page, NOTHING_YET)
        self.assertContains(page, f'href="{reverse("academics:years")}"')
        self.add_year_and_classes()
        page = self.open("fees:late_fines", "head")
        self.assertContains(page, NOTHING_YET)
        self.assertContains(page, "There is no late fine for this year")

    def test_the_leave_list_asks_for_the_leave_year_then_the_kinds_then_leave(self):
        import datetime

        from django.urls import reverse

        from apps.staff.models import LeaveType, LeaveYear, StaffMember

        with self.scope():
            StaffMember.objects.create(staff_number="S-1", full_name="Fake Staff", joining_date=datetime.date(2026, 6, 1))
        for step, action in ((None, "staff:leave_year"), ("year", "staff:leave_kinds"), ("kinds", "staff:leave_add")):
            with self.subTest(step):
                with self.scope():
                    if step == "year":
                        LeaveYear.objects.create(start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2026, 12, 31),
                                                 is_current=True)
                    elif step == "kinds":
                        LeaveType.objects.create(name="Casual leave", code="CL", days_per_year=12)
                page = self.open("staff:leave_list", "head")
                self.assertContains(page, NOTHING_YET, count=1)
                self.assertContains(page, f'href="{reverse(action)}"')

    def test_the_student_list_asks_for_the_year_then_the_classes_first(self):
        from django.urls import reverse

        page = self.open("students:list", "head")
        self.assertContains(page, "There is no current academic year yet.")
        self.assertContains(page, f'href="{reverse("academics:years")}"')
        self.assertNotContains(page, 'name="q"')  # no search box while there is nothing to search
        self.assertNotContains(self.open("students:list", "registrar"), f'href="{reverse("academics:years")}"')
        from apps.core.tests.helpers import school_year

        with self.scope():
            school_year("2026-27")
        self.assertContains(self.open("students:list", "head"), f'href="{reverse("academics:classes")}"')

    def test_a_search_that_finds_nobody_is_not_an_empty_list(self):
        from apps.core.tests.helpers import make_student

        self.add_year_and_classes()
        with self.scope():
            make_student(admission_number="F-1", full_name="Fake Student", class_name="BA Year 1", section="A")
        for live in (False, True):
            with self.subTest(live=live):
                self.client.force_login(self.people["head"])
                from django.urls import reverse

                response = self.client.get(reverse("students:list") + "?q=nobody-like-this", **(LIVE if live else {}))
                self.assertContains(response, NO_MATCH)
                self.assertContains(response, "Clear the search")
                self.assertNotContains(response, NOTHING_YET)

    def test_office_staff_are_told_the_institute_is_still_being_set_up(self):
        for who in ("accountant", "cashier", "registrar", "hr"):
            with self.subTest(who):
                self.assertContains(self.open("home", who), "This institute is still being set up.")
        self.assertNotContains(self.open("home", "head"), "This institute is still being set up.")  # has the checklist
        self.add_year_and_classes()
        self.assertNotContains(self.open("home", "accountant"), "This institute is still being set up.")


class SetupListTests(EmptyStateTests):
    """The setup lists, opened by the head of a brand new institute (no year, no classes, nothing else)."""

    def test_each_setup_list_says_what_to_add_first(self):
        from django.urls import reverse

        for name, action in (("academics:years", "academics:year_create"),
                             ("academics:classes", "academics:class_create"),
                             ("finance:accounts", "finance:bank_create"),
                             ("fees:setup", "academics:years"),
                             ("documents:types", None),
                             ("staff:leave_kinds", None),
                             ("staff:holidays", None),
                             ("staff:departments", None)):
            with self.subTest(name):
                response = self.open(name, "head")
                self.assertContains(response, NOTHING_YET)
                if action:
                    box = response.content.decode().split(NOTHING_YET, 1)[1].split("</div>", 1)[0]
                    self.assertIn(f'href="{reverse(action)}"', box)

    def test_someone_with_no_institute_is_told_whom_to_ask(self):
        nobody = make_user("nobody@example.test")
        self.client.force_login(nobody)
        from django.urls import reverse

        response = self.client.get(reverse("core:select_institute"))
        self.assertContains(response, NOTHING_YET)
        self.assertContains(response, "Ask the system administrator")
