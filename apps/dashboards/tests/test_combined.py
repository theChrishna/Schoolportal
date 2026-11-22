"""The chairman's combined view: read-only, only their own group, same figures as each institute."""

from unittest import mock

from django.db import DatabaseError, connection
from django.db.models import Manager
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_student, make_user
from apps.dashboards import combined
from apps.finance.tests.test_collect import CollectBase

WRITES = ("INSERT", "UPDATE", "DELETE")


class CombinedBase(CollectBase):
    """Institute A: fees charged, one cash payment. Institute X (another group): a student with the same name."""

    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="3000")
        with tenant_scope(self.w.x):
            make_student(admission_number="X-1", full_name="Asha Fakename", class_name="BA Year 1")
        self.other_chairman = make_user("chairman.other@example.test")
        grant(self.other_chairman, Role.CHAIRMAN, group=self.w.other_group)
        self.client.force_login(self.w.chairman)

    def open(self, user=None):
        if user:
            self.client.force_login(user)
        return self.client.get(reverse("dashboards:combined"))


class CombinedFiguresTests(CombinedBase):
    def test_chairman_sees_both_institutes_of_the_group_and_the_total(self):
        page = self.open()
        rows = {r["name"]: r for r in page.context["c"]["rows"]}
        self.assertEqual(set(rows), {"Institute A", "Institute B"})
        self.assertNotContains(page, "Institute X")
        self.assertEqual(rows["Institute A"]["today"], 3000)
        self.assertEqual(rows["Institute A"]["studying"], 2)
        self.assertEqual(page.context["c"]["total"]["owed"], rows["Institute A"]["owed"] + rows["Institute B"]["owed"])
        self.assertContains(page, "Figures as of", count=2)

    def test_figures_match_the_institutes_own_dashboard(self):
        row = {r["name"]: r for r in self.open().context["c"]["rows"]}["Institute A"]
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        own = self.client.get(reverse("dashboards:money"), {"period": "year"}).context["m"]
        self.assertEqual(row["owed"], own["owed"]["owed"])
        self.assertEqual(row["overdue_students"], own["owed"]["overdue_students"])
        self.assertEqual(row["year_total"], own["collected"]["net"])

    def test_chairman_of_another_group_sees_only_their_institute(self):
        page = self.open(self.other_chairman)
        rows = page.context["c"]["rows"]
        self.assertEqual([r["name"] for r in rows], ["Institute X"])
        self.assertEqual(rows[0]["studying"], 1)
        self.assertEqual(rows[0]["today"], 0)  # institute A's payment never shows here
        self.assertNotContains(page, "Institute A")

    def test_only_the_chairman_may_open_it(self):
        for user in (self.w.head_a, self.w.accountant_both, self.w.platform, self.cashier):
            self.assertEqual(self.open(user).status_code, 403, user)

    def test_chairman_home_starts_on_all_institutes(self):
        home = self.client.get(reverse("home"))
        self.assertRedirects(home, reverse("dashboards:combined"))
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        home = self.client.get(reverse("home"))
        self.assertEqual(len(home.context["combined"]["rows"]), 2)
        self.assertContains(home, "Open this institute")


class ReadOnlyTests(CombinedBase):
    def test_only_get_is_accepted(self):
        self.assertEqual(self.client.post(reverse("dashboards:combined")).status_code, 405)

    def test_opening_saves_nothing_but_the_activity_log_line(self):
        self.open()  # the first visit may save the session; measure the second
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.open().status_code, 200)
        writes = [q["sql"] for q in ctx.captured_queries if q["sql"].lstrip().upper().startswith(WRITES)]
        others = [w for w in writes if "core_auditevent" not in w and "django_session" not in w]
        self.assertEqual(others, [])
        self.assertEqual(sum("core_auditevent" in w for w in writes), 1)
        self.assertTrue(AuditEvent.objects.filter(action="combined_view_opened").exists())

    def test_never_uses_the_unfiltered_managers(self):
        original = Manager.get_queryset

        def guarded(manager):
            if manager.name == "unscoped":
                raise AssertionError(f"unscoped used on {manager.model.__name__}")
            return original(manager)

        with mock.patch.object(Manager, "get_queryset", guarded):
            combined.combined(self.w.chairman)

    def test_a_write_inside_is_always_undone(self):
        with tenant_scope(self.w.a):
            with combined.read_only():
                make_student(admission_number="A-NEW", full_name="Should vanish", class_name="BA Year 1")
            from apps.students.models import Student

            self.assertFalse(Student.objects.filter(admission_number="A-NEW").exists())


class ReadOnlyTransactionTests(TransactionTestCase):
    """Outside any other transaction (as in a real page request), the database itself refuses writes."""

    def test_the_database_refuses_any_write(self):
        w = World()
        with tenant_scope(w.a):
            with self.assertRaises(DatabaseError):
                with combined.read_only():
                    make_student(admission_number="A-RO", full_name="Refused", class_name="BA Year 1")
