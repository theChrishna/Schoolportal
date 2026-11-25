from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import grant, make_student, make_user
from apps.dashboards import figures
from apps.fees import accounts
from apps.fees.models import Concession
from apps.finance.tests.test_collect import CollectBase

D = Decimal
YEAR_END = "31-05-2027"


class DashboardBase(CollectBase):
    """Tuition 20,000 a year in two instalments (15-07-2026, 15-01-2027). FAKE today: 10-08-2026."""

    def money_page(self, user=None, **params):
        self.client.force_login(user or self.w.head_a)
        return self.client.get(reverse("dashboards:money"), params)


class FiguresMatchTests(DashboardBase):
    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="12000")  # first instalment and 2,000 of the second

    def test_still_to_pay_matches_fees_tab_and_fees_due_list(self):
        page = self.money_page(period="year")
        owed = page.context["m"]["owed"]
        with tenant_scope(self.w.a):
            tabs = sum(accounts.summary(s, self.year)["owed"] for s in (self.asha, self.bina))
        due = self.client.get(reverse("fees:due"), {"by": YEAR_END}).context["total"]
        self.assertEqual((owed["owed"], tabs, due), (D("18000"), D("18000"), D("18000")))
        # Overdue: Asha's first instalment is paid; Bina joined after it, so nobody is overdue.
        self.assertEqual((owed["overdue"], owed["overdue_students"]), (D("0"), 0))

    def test_collected_matches_the_collections_list(self):
        page = self.money_page()
        self.assertEqual(page.context["m"]["collected"]["received"], D("12000"))
        self.client.force_login(self.w.head_a)
        listed = self.client.get(reverse("finance:collections"))
        self.assertEqual(listed.context["total"], D("12000"))

    def test_periods_today_month_and_year(self):
        self.assertEqual(self.money_page(period="today").context["m"]["collected"]["received"], D("12000"))
        self.assertEqual(self.money_page(period="month", month="2026-07").context["m"]["collected"]["received"], D("0"))
        self.assertEqual(self.money_page(period="month", month="2026-08").context["m"]["collected"]["received"], D("12000"))
        self.assertEqual(self.money_page(period="year").context["m"]["collected"]["received"], D("12000"))

    def test_figures_as_of_is_shown_on_screen_and_on_paper(self):
        page = self.money_page()
        self.assertContains(page, "Figures as of", count=2)  # on the screen and in the print header


class PaidExtraTests(DashboardBase):
    def test_extra_paid_on_one_instalment_shows_the_same_owing_everywhere(self):
        # Asha pays the first instalment (10,000); then a 50% concession: the first instalment is now paid
        # 5,000 more than it costs. The second instalment (now 5,000) is still owed in full, in all three places.
        self.collect(self.cashier, self.asha, amount="10000")
        self.client.force_login(self.w.head_a)
        self.client.post(reverse("fees:concession_ask", args=[self.asha.pk]), {
            "year": self.year.pk, "kind": "sibling", "head": self.tuition.pk, "percent": "50", "reason": "Fake", "step": "save"})
        with tenant_scope(self.w.a):
            concession = Concession.objects.get()
        self.client.post(reverse("fees:concession_decide", args=[concession.pk]), {"decision": "approve"})
        with tenant_scope(self.w.a):
            fees_tab = accounts.summary(self.asha, self.year)
        due_list = {s.full_name: s for s in self.client.get(reverse("fees:due"), {"by": YEAR_END}).context["rows"]}
        dashboard = self.money_page(period="year").context["m"]["owed"]["balances"][self.asha.pk]
        self.assertEqual(fees_tab["owed"], D("5000"))
        self.assertEqual(fees_tab["extra"], D("5000"))
        # Balance = total payable − paid: the ₹5,000 paid ahead on one instalment nets against the ₹5,000 owed on another.
        self.assertEqual((fees_tab["balance"], due_list["Asha Fakename"].balance), (D("0"), D("0")))
        self.assertEqual(due_list["Asha Fakename"].payable, fees_tab["payable"])
        self.assertEqual(due_list["Asha Fakename"].due, D("5000"))
        self.assertEqual(dashboard["owed"], D("5000"))
        self.assertEqual(dashboard["extra"], D("5000"))


class SpeedTests(DashboardBase):
    def queries(self):
        self.client.force_login(self.w.head_a)
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(reverse("dashboards:money"), {"period": "year"})
        return len(ctx.captured_queries)

    def test_the_number_of_queries_does_not_grow_with_students(self):
        self.collect(self.cashier, self.asha, amount="100")
        before = self.queries()
        with tenant_scope(self.w.a):
            for i in range(20):
                make_student(admission_number=f"A-9{i:02d}", full_name=f"Fake Extra {i}", class_name="BA Year 1")
        self.charge("save")
        self.collect(self.cashier, self.asha, amount="100")
        self.assertEqual(self.queries(), before)


class WhoSeesWhatTests(DashboardBase):
    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="3000")
        self.other_cashier = make_user("cashier.b@example.test")
        grant(self.other_cashier, Role.CASHIER, institute=self.w.a)
        self.collect(self.other_cashier, self.bina, amount="700")
        self.registrar = make_user("registrar.a@example.test")
        grant(self.registrar, Role.REGISTRAR, institute=self.w.a)

    def test_cashier_home_shows_only_their_own_collections(self):
        self.client.force_login(self.cashier)
        home = self.client.get(reverse("home"))
        values = {t["label"]: t["value"] for t in home.context["glance"]}
        self.assertEqual(values["My collections today"], "₹3,000.00")
        self.assertNotContains(home, "₹3,700.00")
        self.assertNotContains(home, "Still to pay")
        self.assertEqual(self.client.get(reverse("dashboards:money")).status_code, 403)

    def test_registrar_sees_students_and_documents_but_no_money(self):
        self.client.force_login(self.registrar)
        home = self.client.get(reverse("home"))
        labels = [t["label"] for t in home.context["glance"]]
        self.assertIn("Studying students", labels)
        self.assertNotIn("₹", "".join(str(t["value"]) for t in home.context["glance"]))
        self.assertEqual(self.client.get(reverse("dashboards:money")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboards:scholarships")).status_code, 403)
        students = self.client.get(reverse("dashboards:students"))
        self.assertEqual(students.context["s"]["studying"], 2)

    def test_accountant_sees_only_paying_back_on_the_scholarship_page(self):
        from apps.academics.models import AcademicYear
        from apps.scholarships.models import Application, Scheme

        with tenant_scope(self.w.a):  # one scholarship, so the page shows its figures, not "nothing yet"
            Application.objects.create(student=self.asha, scheme=Scheme.objects.create(name="Fake Scheme", code="FS"),
                                       academic_year=AcademicYear.objects.get(is_current=True))
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        page = self.client.get(reverse("dashboards:scholarships"))
        self.assertContains(page, "Students who must pay back")
        self.assertNotContains(page, "Applications, by status")
        self.assertEqual(self.client.get(reverse("dashboards:students")).status_code, 403)
        glance = {t["label"] for t in self.client.get(reverse("home")).context["glance"]}
        self.assertEqual(glance, {"Collected today", "Cash not yet handed over", "Cheques and DDs waiting to clear",
                                  "Cash handovers to count"})

    def test_head_home_links_overdue_students_to_the_fees_due_list(self):
        self.client.force_login(self.w.head_a)
        tiles = {t["label"]: t for t in self.client.get(reverse("home")).context["glance"]}
        self.assertEqual(tiles["Students with fees overdue"]["url"], reverse("fees:due") + "?by=09-08-2026")
        self.assertEqual(tiles["Collected today"]["value"], "₹3,700.00")

    def test_period_from_falls_back_to_today(self):
        with tenant_scope(self.w.a):
            self.assertEqual(figures.period_from({"period": "nonsense"}).kind, "today")
            self.assertEqual(figures.period_from({"period": "month", "month": "bad"}).kind, "month")
