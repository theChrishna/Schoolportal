"""
Fees agreed at admission (apps/fees/agreements.py): standard and agreed amounts kept, within the limit at once,
above it (or any higher fee) waits for another person, the standard fee is owed meanwhile, changes are new agreements,
and everything goes through the same fee ledger as concessions.
"""

import datetime
from decimal import Decimal
from unittest import mock

from django.urls import reverse

from apps.academics.models import Enrolment
from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import grant, make_user, school_year
from apps.fees import accounts, agreements
from apps.fees.models import AgreedFeeRule, Charge, Concession, FeeAgreement, FeeAgreementLine, FeeRate
from apps.fees.tests.test_fee_structure import FeeBase
from apps.finance import services as money
from apps.students.models import Student

D = Decimal
TODAY = datetime.date(2026, 8, 10)  # FAKE "today": after the first instalment (15-07-2026), before the second (15-01-2027)


class AgreedBase(FeeBase):
    """Tuition ₹20,000 a year (two instalments: 15-07-2026 and 15-01-2027); transport ₹6,000 for those who take it."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plan = self.add_plan()
        self.set_rates(self.plan, tuition="20000", transport="6000")
        self.registrar = make_user("registrar.a@example.test")
        grant(self.registrar, Role.REGISTRAR, institute=self.w.a)

    def login(self, user):
        self.client.force_login(user)
        if user in (self.w.chairman, self.w.accountant_both):
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def limit(self, amount):
        with tenant_scope(self.w.a):
            AgreedFeeRule.objects.create(effective_from=datetime.date(2026, 1, 1), approve_up_to=D(amount))

    def admit(self, user=None, step="", number="A-100", **extra):
        self.login(user or self.w.head_a)
        data = {"admission_number": number, "full_name": "Neha Fakename", "date_of_birth": "01-05-2008",
                "class_choice": f"c:{self.ba1.pk}", "status": "active", "admission_type": "admitted",
                "admission_date": "01-06-2026", "step": step, **extra}
        return self.client.post(reverse("students:create"), data)

    def agreed(self, tuition, reason="Agreed with the father at the counter", kind="agreed", **extra):
        return {f"agreed_{self.tuition.pk}": tuition, "reason_kind": kind, "reason": reason, **extra}

    def student(self, number="A-100"):
        with tenant_scope(self.w.a):
            return Student.objects.get(admission_number=number)

    def owed(self, student):
        with tenant_scope(self.w.a):
            return accounts.summary(student, self.year)

    def agreement(self, student):
        with tenant_scope(self.w.a):
            return FeeAgreement.objects.filter(student=student).latest("agreed_at")

    def entries(self, student, kind):
        with tenant_scope(self.w.a):
            return sorted(Charge.objects.filter(student=student, kind=kind).values_list("amount", flat=True))

    def decide(self, user, agreement, decision="approve", note=""):
        self.login(user)
        return self.client.post(reverse("fees:agreement_decide", args=[agreement.pk]), {"decision": decision, "note": note})


class AdmissionTests(AgreedBase):
    def test_a_standard_admission_is_charged_at_once_without_a_check_page(self):
        response = self.admit()
        student = self.student()
        self.assertRedirects(response, reverse("students:detail", args=[student.pk]))
        self.assertEqual(self.entries(student, Charge.Kind.FEE), [D("10000"), D("10000")])
        self.assertEqual(self.owed(student)["owed"], D("20000"))
        with tenant_scope(self.w.a):
            self.assertFalse(FeeAgreement.objects.exists())

    def test_transferred_in_mid_year_pays_only_the_later_instalments_and_takes_transport(self):
        self.admit(admission_type="transferred_in", admission_date="20-09-2026", **{f"takes_{self.transport.pk}": "on"})
        student = self.student()
        with tenant_scope(self.w.a):
            self.assertEqual(student.enrolments.get().how, Enrolment.How.TRANSFERRED_IN)
            due = sorted(Charge.objects.filter(student=student).values_list("label", "amount"))
        self.assertEqual(due, [("Transport fee – Second instalment", D("3000")), ("Tuition fee – Second instalment", D("10000"))])

    def test_a_reason_is_needed_when_the_fee_differs(self):
        page = self.admit(step="check", **self.agreed("18000", reason="", kind=""))
        self.assertContains(page, "The agreed fee differs from the standard fee: please choose why.")
        self.assertContains(page, "Please write a few words about why.")
        with tenant_scope(self.w.a):
            self.assertFalse(Student.objects.filter(admission_number="A-100").exists())

    def test_within_the_limit_it_takes_effect_at_once_after_a_short_check_page(self):
        self.limit("3000")
        check = self.admit(step="check", **self.agreed("18000"))
        self.assertContains(check, "Within the limit of ₹3,000.00 less: it takes effect at once.")
        self.assertContains(check, "₹2,000.00 less")
        self.assertContains(check, "15-01-2027")
        with tenant_scope(self.w.a):
            self.assertFalse(Student.objects.filter(admission_number="A-100").exists())  # nothing saved yet
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual((a.status, a.needs_approval, a.total_standard, a.total_agreed, a.limit),
                         (FeeAgreement.Status.APPROVED, False, D("20000"), D("18000"), D("3000")))
        with tenant_scope(self.w.a):
            self.assertEqual(list(FeeAgreementLine.objects.filter(agreement=a).values_list("standard", "agreed")),
                             [(D("20000"), D("18000"))])
            c = Concession.objects.get(student=student)
            self.assertEqual((c.kind, c.amount, c.status, c.agreement_id), ("agreed", D("2000"), "approved", a.pk))
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-1000"), D("-1000")])
        self.assertEqual(self.owed(student)["owed"], D("18000"))
        self.assertTrue(AuditEvent.objects.filter(action="fee_agreed").exists())
        self.assertTrue(AuditEvent.objects.filter(action="fee_agreement_approved", changes__at_once=True).exists())

    def test_above_the_limit_it_waits_and_the_standard_fee_is_owed_until_another_person_approves(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("15000"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual(a.status, FeeAgreement.Status.WAITING)
        self.assertEqual(self.owed(student)["owed"], D("20000"))  # standard fee meanwhile
        # The head agreed it, so the head cannot decide it.
        page = self.decide(self.w.head_a, a)
        self.assertContains(page, "You agreed this fee yourself.")
        self.assertEqual(self.agreement(student).status, FeeAgreement.Status.WAITING)
        self.decide(self.w.chairman, a)
        a = self.agreement(student)
        self.assertEqual((a.status, a.decided_by), (FeeAgreement.Status.APPROVED, self.w.chairman))
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-2500"), D("-2500")])
        self.assertEqual(self.owed(student)["owed"], D("15000"))

    def test_with_no_rule_saved_every_lower_fee_waits(self):
        self.admit(step="save", **self.agreed("19999"))
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.WAITING)

    def test_a_higher_fee_always_waits_and_becomes_agreed_extra(self):
        self.limit("100000")
        check = self.admit(step="check", **self.agreed("21000", kind="other", reason="Extra coaching agreed"))
        self.assertContains(check, "A higher fee always waits for approval.")
        self.admit(step="save", **self.agreed("21000", kind="other", reason="Extra coaching agreed"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual((a.status, a.more), (FeeAgreement.Status.WAITING, D("1000")))
        self.decide(self.w.chairman, a)
        self.assertEqual(self.entries(student, Charge.Kind.AGREED_EXTRA), [D("500"), D("500")])
        self.assertEqual(self.owed(student)["owed"], D("21000"))
        with tenant_scope(self.w.a):
            self.assertFalse(Concession.objects.filter(student=student).exists())

    def test_refusing_needs_a_note_and_changes_nothing(self):
        self.admit(step="save", **self.agreed("15000"))
        a = self.agreement(self.student())
        self.assertContains(self.decide(self.w.chairman, a, "refuse"), "Please write why it is refused.")
        self.decide(self.w.chairman, a, "refuse", note="Not agreed by the management")
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.REFUSED)
        self.assertEqual(self.owed(self.student())["owed"], D("20000"))


class RoleTests(AgreedBase):
    def test_the_registrar_sees_only_the_standard_fee(self):
        self.login(self.registrar)
        part = self.client.post(reverse("students:admission_fees"), {"class_choice": f"c:{self.ba1.pk}"})
        self.assertContains(part, "₹20,000.00")
        self.assertNotContains(part, "agreed_")
        self.assertContains(part, "the accountant records it on the student's Fees tab")
        # Agreed amounts sent anyway are ignored: the standard fee is charged.
        self.admit(self.registrar, step="save", **self.agreed("10000"))
        student = self.student()
        self.assertEqual(self.owed(student)["owed"], D("20000"))
        with tenant_scope(self.w.a):
            self.assertFalse(FeeAgreement.objects.exists())
        self.assertEqual(self.client.get(reverse("fees:agree", args=[student.pk])).status_code, 403)

    def test_the_accountant_records_it_on_the_fees_tab_and_the_head_approves(self):
        self.admit()  # standard fee, by the head
        student = self.student()
        self.login(self.w.accountant_both)
        page = self.client.get(reverse("fees:agree", args=[student.pk]))
        self.assertContains(page, f'name="agreed_{self.tuition.pk}"')
        data = {**self.agreed("17000", kind="sibling", reason="Elder brother in BA Year 2")}
        self.assertContains(self.client.post(reverse("fees:agree", args=[student.pk]), {**data, "step": "check"}),
                            "it waits for approval")
        self.client.post(reverse("fees:agree", args=[student.pk]), {**data, "step": "save"})
        a = self.agreement(student)
        self.assertEqual((a.status, a.agreed_by), (FeeAgreement.Status.WAITING, self.w.accountant_both))
        self.assertEqual(self.client.get(reverse("fees:agreement_decide", args=[a.pk])).status_code, 403)
        self.decide(self.w.head_a, a)
        self.assertEqual(self.owed(student)["owed"], D("17000"))
        tab = self.client.get(reverse("students:detail", args=[student.pk]), {"tab": "fees"})
        self.assertContains(tab, "Admission fee agreed")
        self.assertContains(tab, "Standard ₹20,000.00, agreed ₹17,000.00 (₹3,000.00 less).")
        self.assertContains(tab, "approved by head.a@example.test")

    def test_the_limit_is_set_by_head_and_chairman_and_kept_on_each_agreement(self):
        self.login(self.w.accountant_both)
        self.assertEqual(self.client.get(reverse("fees:agreed_rule")).status_code, 403)
        self.login(self.w.head_a)
        self.client.post(reverse("fees:agreed_rule"), {"approve_up_to": "2500", "effective_from": "01-08-2026"})
        self.admit(step="save", **self.agreed("18000"))
        a = self.agreement(self.student())
        self.assertEqual((a.limit, a.status), (D("2500"), FeeAgreement.Status.APPROVED))
        self.client.post(reverse("fees:agreed_rule"), {"approve_up_to": "0", "effective_from": "05-08-2026"})
        self.assertEqual(self.agreement(self.student()).limit, D("2500"))  # an earlier agreement keeps its limit


class LedgerTests(AgreedBase):
    def test_a_change_is_a_new_agreement_and_only_the_difference_is_entered(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        first = self.agreement(student)
        self.login(self.w.head_a)
        self.client.post(reverse("fees:agree", args=[student.pk]), {**self.agreed("16000", reason="Second child joined"), "step": "save"})
        second = self.agreement(student)
        self.assertEqual((second.status, second.replaces_id), (FeeAgreement.Status.WAITING, first.pk))
        self.assertEqual(self.owed(student)["owed"], D("18000"))  # the first one stays in force meanwhile
        self.decide(self.w.chairman, second)
        with tenant_scope(self.w.a):
            first.refresh_from_db()
            self.assertEqual(first.status, FeeAgreement.Status.REPLACED)
            self.assertEqual(Concession.objects.get(agreement=first).status, Concession.Status.ENDED)
            self.assertEqual(Concession.objects.get(agreement=second).amount, D("4000"))
            line = FeeAgreementLine.objects.filter(agreement=first).first()
            with self.assertRaises(PermissionError):
                line.save()
            with self.assertRaises(PermissionError):
                line.delete()
        self.assertEqual(self.owed(student)["owed"], D("16000"))
        # Entries were only added: -1000 each, then the difference of -1000 each.
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-1000"), D("-1000"), D("-1000"), D("-1000")])

    def test_create_the_fee_charges_later_skips_students_already_charged(self):
        self.admit()  # charged at admission
        student = self.student()
        check = self.charge("check")
        self.assertEqual(check.status_code, 200)
        self.charge("save")
        with tenant_scope(self.w.a):
            self.assertEqual(Charge.objects.filter(student=student, kind=Charge.Kind.FEE).count(), 2)  # not twice
            self.assertEqual(Charge.objects.filter(student=self.asha, kind=Charge.Kind.FEE).count(), 2)  # others charged now

    def test_an_agreed_fee_made_before_the_class_is_charged_follows_when_it_is_charged(self):
        self.limit("5000")
        self.login(self.w.head_a)
        self.client.post(reverse("fees:agree", args=[self.asha.pk]), {**self.agreed("16000"), "step": "save"})
        self.assertEqual(self.agreement(self.asha).status, FeeAgreement.Status.APPROVED)
        self.assertEqual(self.entries(self.asha, Charge.Kind.FEE), [])  # not charged yet
        self.charge("save")
        self.assertEqual(self.entries(self.asha, Charge.Kind.CONCESSION), [D("-2000"), D("-2000")])
        self.assertEqual(self.owed(self.asha)["owed"], D("16000"))


class PaidBeforeApprovalTests(AgreedBase):
    """The family pays the standard fee while the lower fee waits; once approved, the existing money steps handle it."""

    def setUp(self):
        super().setUp()
        self.cashier = make_user("cashier.a@example.test")
        grant(self.cashier, Role.CASHIER, institute=self.w.a)

    def pay(self, student, amount):
        self.login(self.cashier)
        return self.client.post(reverse("finance:collect", args=[student.pk]),
                                {"kind": "cash", "paid_by": "Fake Parent", "step": "save", "amount": amount})

    def waiting_then_paid(self, **extra):
        self.admit(step="save", **self.agreed("15000"), **extra)
        student = self.student()
        self.login(self.cashier)
        notice = self.client.get(reverse("finance:collect", args=[student.pk]))
        self.assertContains(notice, "is waiting for approval. Until then the standard fee is owed")
        self.pay(student, "20000")  # the whole standard tuition
        self.decide(self.w.chairman, self.agreement(student))
        return student

    def test_the_extra_amount_can_be_refunded(self):
        student = self.waiting_then_paid()
        with tenant_scope(self.w.a):
            self.assertEqual(money.extra_total(student), D("5000"))
            self.assertEqual(money.refund_room(student), D("5000"))
        self.login(self.w.accountant_both)
        self.client.post(reverse("finance:refund_ask", args=[student.pk]), {"amount": "5000", "reason": "Lower fee approved", "step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(list(student.refunds.values_list("amount", "status")), [(D("5000.00"), "asked")])

    def test_the_extra_amount_can_pay_another_instalment(self):
        student = self.waiting_then_paid(**{f"takes_{self.transport.pk}": "on"})
        self.login(self.w.accountant_both)
        self.client.post(reverse("finance:move_extra", args=[student.pk]), {"step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(money.extra_total(student), D("0"))
            self.assertEqual(money.still_owed(student), D("1000"))  # transport 6,000 less the 5,000 moved


class ListTests(AgreedBase):
    LIVE = {"HTTP_HX_REQUEST": "true"}

    def test_the_concessions_page_lists_all_agreed_fees_of_a_year_live(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        self.admit(step="save", number="A-101", **self.agreed("12000", kind="staff_ward", reason="Mother teaches here"))
        self.login(self.w.head_a)
        concessions = self.client.get(reverse("fees:concessions"))
        self.assertContains(concessions, "1 fee agreed at admission is waiting for approval.")
        self.assertContains(concessions, "Fees agreed at admission")
        page = self.client.get(reverse("fees:agreed_list"), {"year": self.year.pk}, **self.LIVE)
        self.assertNotContains(page, "<html")
        self.assertContains(page, "₹2,000.00 less")
        self.assertContains(page, "₹8,000.00 less")
        self.assertContains(page, "1 agreed fee in force: ₹2,000.00 less, ₹0.00 more · 1 waiting for approval")
        only = self.client.get(reverse("fees:agreed_list"), {"year": self.year.pk, "reason": "staff_ward"}, **self.LIVE)
        self.assertContains(only, "Mother teaches here")
        self.assertNotContains(only, "Agreed with the father")
        # Another institute sees none of it; a role without the fees lists gets nothing.
        head_b = make_user("head.b@example.test")
        grant(head_b, Role.INSTITUTE_HEAD, institute=self.w.b)
        with tenant_scope(self.w.b):
            school_year("2026-27")
        self.login(head_b)
        self.assertNotContains(self.client.get(reverse("fees:agreed_list"), **self.LIVE), "Neha Fakename")
        self.login(self.registrar)
        self.assertEqual(self.client.get(reverse("fees:agreed_list"), **self.LIVE).status_code, 403)

    def test_the_rate_split_matches_the_ledger(self):
        with tenant_scope(self.w.a):
            rate = FeeRate.objects.get(head=self.tuition)
            lines = agreements.with_agreed(agreements.standard_lines(self.year, self.ba1), {self.tuition.pk: D("15001")})
            rows = agreements.schedule(lines)
        # ₹4,999 less: ₹2,500 off the first instalment (whole rupees) and the rest (₹2,499) off the last, as the ledger does.
        self.assertEqual([(r["standard"], r["agreed"]) for r in rows], [(D("10000"), D("7500")), (D("10000"), D("7501"))])
        self.assertEqual(rate.amount, D("20000"))
        self.admit(step="save", **self.agreed("15001"))
        self.decide(self.w.chairman, self.agreement(self.student()))
        self.assertEqual(self.entries(self.student(), Charge.Kind.CONCESSION), [D("-2500"), D("-2499")])


class LiveTableTests(AgreedBase):
    def test_the_live_fee_table_keeps_what_was_typed_and_shows_no_errors_yet(self):
        self.login(self.w.head_a)
        part = self.client.post(reverse("students:admission_fees"), {
            "class_choice": f"c:{self.ba1.pk}", f"takes_{self.transport.pk}": "on", f"agreed_{self.tuition.pk}": "18000",
            "reason_kind": "", "reason": ""})
        self.assertContains(part, 'value="18000"')
        self.assertContains(part, "₹2,000.00 less")
        self.assertContains(part, "₹6,000.00")  # transport is now on the list
        self.assertNotContains(part, "please choose why")
