import datetime
from decimal import Decimal

from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.fees import accounts
from apps.fees.models import Charge, Concession, FeeRate, LateFineRule
from apps.students.models import Student
from apps.students.status import StudentStatus

from .test_fee_structure import FeeBase

D = Decimal


class StudentFeesBase(FeeBase):
    """Tuition 20,000 a year in two instalments (15-07-2026 and 15-01-2027), charged to BA Year 1."""

    def setUp(self):
        super().setUp()
        self.plan = self.add_plan()
        self.set_rates(self.plan, tuition="20000")
        self.charge("save")

    def owed(self, student):
        with tenant_scope(self.w.a):
            return accounts.summary(student, self.year)["owed"]

    def ask(self, user, step="save", **data):
        self.client.force_login(user)
        if user == self.w.accountant_both:
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        return self.client.post(reverse("fees:concession_ask", args=[self.asha.pk]),
                                {"year": self.year.pk, "reason": "Sister in BA Year 3", "step": step, **data})

    def concession(self):
        with tenant_scope(self.w.a):
            return Concession.objects.latest("asked_at")

    def decide(self, concession, decision, note=""):
        self.client.force_login(self.w.head_a)
        return self.client.post(reverse("fees:concession_decide", args=[concession.pk]), {"decision": decision, "note": note})


class ConcessionTests(StudentFeesBase):
    def test_accountant_asks_head_approves_and_the_fee_goes_down(self):
        check = self.ask(self.w.accountant_both, step="check", kind="sibling", head=self.tuition.pk, percent="50")
        self.assertContains(check, "50% of Tuition fee")
        self.ask(self.w.accountant_both, kind="sibling", head=self.tuition.pk, percent="50")
        self.assertEqual(self.owed(self.asha), D("20000"))  # nothing changes before approval
        # The accountant cannot approve.
        self.assertEqual(self.client.get(reverse("fees:concession_decide", args=[self.concession().pk])).status_code, 403)
        self.decide(self.concession(), "approve")
        self.assertEqual(self.owed(self.asha), D("10000"))
        self.assertTrue(AuditEvent.objects.filter(action="concession_approved").exists())

    def test_refusing_needs_a_note(self):
        self.ask(self.w.head_a, kind="sibling", percent="25")
        response = self.decide(self.concession(), "refuse")
        self.assertContains(response, "Please write why it is refused.")
        self.decide(self.concession(), "refuse", note="No sibling found")
        self.assertEqual(self.concession().status, Concession.Status.REFUSED)
        self.assertEqual(self.owed(self.asha), D("20000"))

    def test_rte_waives_the_whole_fee_and_the_head_may_approve_their_own_request(self):
        self.ask(self.w.head_a, kind="rte")
        self.decide(self.concession(), "approve")
        self.assertEqual(self.owed(self.asha), D("0"))

    def test_a_yearly_amount_is_spread_like_the_fee_and_follows_a_correction(self):
        self.ask(self.w.head_a, kind="staff_ward", amount="3001")
        self.decide(self.concession(), "approve")
        with tenant_scope(self.w.a):
            parts = sorted(Charge.objects.filter(student=self.asha, kind=Charge.Kind.CONCESSION).values_list("amount", flat=True))
            self.assertEqual(parts, [D("-1501"), D("-1500")])
            rate = FeeRate.objects.get(head=self.tuition)
        self.assertEqual(self.owed(self.asha), D("16999"))
        # A percentage concession follows a corrected fee.
        self.client.post(reverse("fees:concession_end", args=[self.concession().pk]), {"reason": "Parent left the staff"})
        self.assertEqual(self.owed(self.asha), D("20000"))
        self.ask(self.w.head_a, kind="sibling", percent="10")
        self.decide(self.concession(), "approve")
        self.client.post(reverse("fees:correct", args=[rate.pk]), {"amount": "30000", "reason": "Typed wrongly", "step": "save"})
        self.assertEqual(self.owed(self.asha), D("27000"))


class CancelAndAddTests(StudentFeesBase):
    def test_leaving_offers_to_cancel_only_instalments_not_yet_due(self):
        response = self.client.post(reverse("students:status", args=[self.asha.pk]), {
            "to_status": "left", "effective_date": "30-09-2026", "reason": "Took transfer certificate"})
        self.assertIn(reverse("fees:cancel", args=[self.asha.pk]), response["Location"])
        page = self.client.get(response["Location"])
        self.assertEqual([r["due_date"] for r in page.context["rows"]], [datetime.date(2027, 1, 15)])
        data = {"year": self.year.pk, "leaving": "1", "line": [r["key"] for r in page.context["rows"]],
                "reason": "Left on 30-09-2026"}
        self.assertContains(self.client.post(reverse("fees:cancel", args=[self.asha.pk]), {**data, "step": "check"}),
                            "In all ₹10,000.00 is taken off.")
        self.client.post(reverse("fees:cancel", args=[self.asha.pk]), {**data, "step": "save"})
        self.assertEqual(self.owed(self.asha), D("10000"))  # the first instalment was due before leaving: still owed

    def test_head_adds_an_instalment_missed_by_a_student_who_joined_later(self):
        self.assertEqual(self.owed(self.bina), D("10000"))
        url = reverse("fees:add_missed", args=[self.bina.pk])
        page = self.client.get(url, {"year": self.year.pk})
        key = page.context["rows"][0]["key"]
        self.assertContains(self.client.post(url, {"year": self.year.pk, "line": key, "reason": "", "step": "check"}),
                            "Please fill this in.")
        self.client.post(url, {"year": self.year.pk, "line": key, "reason": "Joined late but attended from July", "step": "save"})
        self.assertEqual(self.owed(self.bina), D("20000"))
        with tenant_scope(self.w.a):
            self.assertTrue(Charge.objects.filter(student=self.bina, added_by_hand=True).exists())


class LateFineTests(StudentFeesBase):
    def test_fines_are_suggested_with_a_limit_and_confirmed_by_a_person(self):
        with tenant_scope(self.w.a):
            LateFineRule.objects.create(year=self.year, grace_days=10, amount=D("500"), cap=D("800"))
            rule, rows = accounts.late_fine_suggestions(self.year, today=datetime.date(2027, 2, 1))
        asha = [r for r in rows if r["student"].pk == self.asha.pk]
        self.assertEqual([r["fine"] for r in asha], [D("500"), D("300")])  # the limit is 800 a year
        self.assertEqual(len([r for r in rows if r["student"].pk == self.bina.pk]), 1)  # only her second instalment
        with tenant_scope(self.w.a):
            self.assertFalse(Charge.objects.filter(kind=Charge.Kind.LATE_FINE).exists())  # only suggested

    def test_confirmed_fines_are_not_suggested_again(self):
        from django.test import RequestFactory

        with tenant_scope(self.w.a):
            LateFineRule.objects.create(year=self.year, grace_days=10, amount=D("500"), cap=D("800"))
            _rule, rows = accounts.late_fine_suggestions(self.year, today=datetime.date(2026, 8, 1))
            self.assertEqual(len(rows), 1)  # Asha's first instalment; Bina joined after it
            request = RequestFactory().post("/")
            request.user = self.w.head_a
            accounts.confirm_fines(request=request, year=self.year, chosen=rows)
            self.assertEqual(Charge.objects.get(kind=Charge.Kind.LATE_FINE).amount, D("500"))
            _rule, again = accounts.late_fine_suggestions(self.year, today=datetime.date(2026, 8, 1))
        self.assertEqual(again, [])
        page = self.client.get(reverse("fees:late_fines"), {"year": self.year.pk})
        self.assertContains(page, "Late fines to confirm")
        self.assertTrue(AuditEvent.objects.filter(action="late_fines_confirmed").exists())


class PagesTests(StudentFeesBase):
    def test_fees_tab_statement_and_due_list(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        tab = self.client.get(reverse("students:detail", args=[self.asha.pk]), {"tab": "fees"})
        self.assertContains(tab, "Still to pay for the year")
        self.assertContains(tab, "Ask for a concession")
        self.assertNotContains(tab, "Cancel an instalment")  # only the chairman or head
        self.assertEqual(self.client.get(reverse("fees:statement", args=[self.asha.pk])).status_code, 200)
        due = self.client.get(reverse("fees:due"), {"by": "31-12-2026"})
        self.assertEqual([s.full_name for s in due.context["rows"]], ["Asha Fakename"])  # Bina owes nothing yet by then
        self.assertEqual(due.context["total"], D("10000"))
        later = self.client.get(reverse("fees:due"), {"by": "31-01-2027"})
        self.assertEqual(later.context["total"], D("30000"))
        excel = self.client.get(reverse("fees:due"), {"by": "31-01-2027", "download": "xlsx"})
        self.assertEqual(excel["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    def test_registrar_cannot_see_fees(self):
        from apps.core.roles import Role
        from apps.core.tests.helpers import grant, make_user

        registrar = make_user("registrar.fees@example.test")
        grant(registrar, Role.REGISTRAR, institute=self.w.a)
        self.client.force_login(registrar)
        self.assertEqual(self.client.get(reverse("fees:due")).status_code, 403)
        tab = self.client.get(reverse("students:detail", args=[self.asha.pk]), {"tab": "fees"})
        self.assertNotContains(tab, "Still to pay for the year")

    def test_other_institute_sees_no_fees(self):
        with tenant_scope(self.w.b):
            self.assertFalse(Charge.objects.exists())
            self.assertFalse(Student.objects.filter(status=StudentStatus.ACTIVE).exists())
