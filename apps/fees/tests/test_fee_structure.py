import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, make_student, school_class, school_year
from apps.fees import services
from apps.fees.models import Charge, FeeHead, FeeRate, Instalment, InstalmentPlan, OptionalFee
from apps.students.models import Student

D = Decimal


class SplitTests(TestCase):
    def shares(self, *values):
        return [Instalment(number=n, share=D(v)) for n, v in enumerate(values, start=1)]

    def test_whole_rupees_with_the_remainder_on_the_last_instalment(self):
        parts = [a for _i, a in services.split(D("10000"), self.shares("33.33", "33.33", "33.34"))]
        self.assertEqual(parts, [D("3333"), D("3333"), D("3334")])
        parts = [a for _i, a in services.split(D("25001"), self.shares("50", "50"))]
        self.assertEqual(parts, [D("12501"), D("12500")])
        self.assertEqual(sum(a for _i, a in services.split(D("1000"), self.shares(*services.equal_shares(12)))), D("1000"))

    def test_equal_shares_add_up_to_100(self):
        self.assertEqual(services.equal_shares(3), [D("33.33"), D("33.33"), D("33.34")])
        self.assertEqual(sum(services.equal_shares(12)), 100)


class FeeBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        with tenant_scope(cls.w.a):
            cls.year = school_year("2026-27")
            cls.ba1 = school_class("BA Year 1", "A")[0]
            cls.asha = make_student(admission_number="A-1", full_name="Asha Fakename", class_name="BA Year 1",
                                    admission_date=datetime.date(2026, 6, 1))
            cls.bina = make_student(admission_number="A-2", full_name="Bina Fakename", class_name="BA Year 1",
                                    admission_date=datetime.date(2026, 9, 20))  # joined after the first instalment
            cls.tuition = FeeHead.objects.create(name="Tuition fee", position=1)
            cls.transport = FeeHead.objects.create(name="Transport fee", who_pays=FeeHead.Who.OPTIONAL, position=2)

    def setUp(self):
        self.client.force_login(self.w.head_a)

    def add_plan(self, pattern="two", first_due="15-07-2026", name="Two instalments"):
        self.client.post(reverse("fees:plan_create"), {"year": self.year.pk, "name": name, "pattern": pattern,
                                                       "first_due": first_due})
        with tenant_scope(self.w.a):
            return InstalmentPlan.objects.get(name=name)

    def set_rates(self, plan, tuition="20000", transport=""):
        return self.client.post(reverse("fees:rates", args=[self.year.pk, self.ba1.pk]), {
            f"amount_{self.tuition.pk}": tuition, f"plan_{self.tuition.pk}": plan.pk,
            f"amount_{self.transport.pk}": transport, f"plan_{self.transport.pk}": plan.pk if transport else ""})

    def charge(self, step):
        return self.client.post(reverse("fees:charge"), {"year": self.year.pk, "school_class": self.ba1.pk, "step": step})


class PlanAndRateTests(FeeBase):
    def test_two_instalments_six_months_apart_with_equal_shares(self):
        plan = self.add_plan()
        with tenant_scope(self.w.a):
            rows = list(plan.instalments.values_list("label", "due_date", "share"))
        self.assertEqual(rows, [("First instalment", datetime.date(2026, 7, 15), D("50.00")),
                                ("Second instalment", datetime.date(2027, 1, 15), D("50.00"))])

    def test_shares_must_add_up_to_100(self):
        plan = self.add_plan()
        with tenant_scope(self.w.a):
            first, second = plan.instalments.all()
        response = self.client.post(reverse("fees:plan", args=[plan.pk]), {
            "form-TOTAL_FORMS": 3, "form-INITIAL_FORMS": 2,
            "form-0-id": first.pk, "form-0-label": first.label, "form-0-due_date": "15-07-2026", "form-0-share": "60",
            "form-1-id": second.pk, "form-1-label": second.label, "form-1-due_date": "15-01-2027", "form-1-share": "30",
            "form-2-label": "", "form-2-due_date": "", "form-2-share": ""})
        self.assertContains(response, "They must add up to 100")

    def test_a_fee_needs_a_plan(self):
        plan = self.add_plan()
        response = self.client.post(reverse("fees:rates", args=[self.year.pk, self.ba1.pk]), {
            f"amount_{self.tuition.pk}": "20000", f"plan_{self.tuition.pk}": ""})
        self.assertContains(response, "Choose when this fee is paid.")
        self.set_rates(plan)
        with tenant_scope(self.w.a):
            self.assertEqual(FeeRate.objects.get().amount, D("20000"))

    def test_only_chairman_and_head_set_up_fees(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get(reverse("fees:setup")).status_code, 403)
        self.client.force_login(self.w.chairman)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get(reverse("fees:setup")).status_code, 200)


class ChargeTests(FeeBase):
    def setUp(self):
        super().setUp()
        self.plan = self.add_plan()
        self.set_rates(self.plan, tuition="20001", transport="6000")
        with tenant_scope(self.w.a):
            OptionalFee.objects.create(student=self.asha, year=self.year, head=self.transport)

    def test_check_page_counts_and_saves_nothing(self):
        page = self.charge("check")
        self.assertContains(page, "2 students of 2 studying get new fee entries")
        # Asha: 2 tuition + 2 transport; Bina joined 20-09-2026: only the second tuition instalment.
        self.assertContains(page, "5 entries, ₹36,001.00 in all")
        self.assertContains(page, 'Bina Fakename (<span class="id-number">A-2</span>): joined 20-09-2026, 1 instalment not charged')
        with tenant_scope(self.w.a):
            self.assertFalse(Charge.objects.exists())

    def test_save_creates_whole_rupee_instalments_once(self):
        self.charge("save")
        with tenant_scope(self.w.a):
            asha = list(Charge.objects.filter(student=self.asha, head=self.tuition).values_list("amount", flat=True))
            self.assertEqual(asha, [D("10001"), D("10000")])
            self.assertEqual(Charge.objects.filter(student=self.bina).count(), 1)
            self.assertEqual(Charge.objects.filter(student=self.asha, head=self.transport).count(), 2)
        self.assertTrue(AuditEvent.objects.filter(action="fee_charges_created").exists())
        again = self.charge("save")
        self.assertContains(again, "There is nothing new to charge")
        with tenant_scope(self.w.a):
            self.assertEqual(Charge.objects.count(), 5)

    def test_charges_are_never_changed_or_deleted(self):
        self.charge("save")
        with tenant_scope(self.w.a):
            charge = Charge.objects.first()
            charge.amount = D("1")
            with self.assertRaises(PermissionError):
                charge.save()
            with self.assertRaises(PermissionError):
                charge.delete()

    def test_charged_plan_and_fee_are_locked(self):
        self.charge("save")
        with tenant_scope(self.w.a):
            rate = FeeRate.objects.get(head=self.tuition)
        self.set_rates(self.plan, tuition="99999", transport="6000")
        with tenant_scope(self.w.a):
            self.assertEqual(FeeRate.objects.get(pk=rate.pk).amount, D("20001"))
        response = self.client.post(reverse("fees:plan", args=[self.plan.pk]), {"form-TOTAL_FORMS": 0, "form-INITIAL_FORMS": 0})
        self.assertRedirects(response, reverse("fees:plan", args=[self.plan.pk]), fetch_redirect_response=False)
        with tenant_scope(self.w.a):
            self.assertEqual(self.plan.instalments.count(), 2)

    def test_correcting_a_charged_fee_adds_correction_entries(self):
        self.charge("save")
        with tenant_scope(self.w.a):
            rate = FeeRate.objects.get(head=self.tuition)
        url = reverse("fees:correct", args=[rate.pk])
        check = self.client.post(url, {"amount": "22001", "reason": "Fee typed wrongly", "step": "check"})
        self.assertContains(check, "2 students get a correction entry; in all ₹3,000.00")
        self.client.post(url, {"amount": "22001", "reason": "Fee typed wrongly", "step": "save"})
        with tenant_scope(self.w.a):
            corrections = Charge.objects.filter(kind=Charge.Kind.CORRECTION)
            self.assertEqual(sorted(corrections.values_list("amount", flat=True)), [D("1000"), D("1000"), D("1000")])
            self.assertEqual(FeeRate.objects.get(pk=rate.pk).amount, D("22001"))
            owed = sum(Charge.objects.filter(student=self.asha, head=self.tuition).values_list("amount", flat=True))
            self.assertEqual(owed, D("22001"))


class CopyTests(FeeBase):
    def test_copy_moves_dates_a_year_on_and_copies_the_fees(self):
        plan = self.add_plan()
        self.set_rates(plan)
        with tenant_scope(self.w.a):
            next_year = school_year("2027-28", current=False)
        data = {"from_year": self.year.pk, "to_year": next_year.pk}
        self.assertContains(self.client.post(reverse("fees:copy"), {**data, "step": "check"}), "1 instalment plans and 1 fees")
        self.client.post(reverse("fees:copy"), {**data, "step": "save"})
        with tenant_scope(self.w.a):
            copied = InstalmentPlan.objects.get(year=next_year)
            self.assertEqual([i.due_date for i in copied.instalments.all()],
                             [datetime.date(2027, 7, 15), datetime.date(2028, 1, 15)])
            self.assertEqual(FeeRate.objects.get(year=next_year).plan, copied)
        again = self.client.post(reverse("fees:copy"), {**data, "step": "save"})
        self.assertContains(again, "Copying is only for an empty year")

    def test_other_institute_cannot_see_the_fees(self):
        self.add_plan()
        with tenant_scope(self.w.b):
            self.assertFalse(InstalmentPlan.objects.exists())
            self.assertFalse(Student.objects.filter(admission_number="A-1").exists())
