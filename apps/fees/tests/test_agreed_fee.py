"""
Fees agreed at admission as ONE total (apps/fees/agreements.py): "Same as the fee structure" ticked by default, one
agreed total split by the portal over every charged instalment (whole rupees, remainder on the last), or by kind of fee
by hand; within the limits at once, otherwise another person decides and the fee structure is owed meanwhile; changes
add only the difference; agreements made before the single total keep working.
"""

import datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.conf import settings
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
STRUCTURE, AGREED = FeeAgreement.Basis.STRUCTURE, FeeAgreement.Basis.AGREED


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
        self.cashier = make_user("cashier.a@example.test")
        grant(self.cashier, Role.CASHIER, institute=self.w.a)

    def login(self, user):
        self.client.force_login(user)
        if user in (self.w.chairman, self.w.accountant_both):
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def limit(self, amount, higher="0"):
        with tenant_scope(self.w.a):
            AgreedFeeRule.objects.create(effective_from=datetime.date(2026, 1, 1), approve_up_to=D(amount),
                                         higher_up_to=D(higher))

    def admit(self, user=None, step="", number="A-100", **extra):
        self.login(user or self.w.head_a)
        data = {"admission_number": number, "full_name": "Neha Fakename", "date_of_birth": "01-05-2008",
                "class_choice": f"c:{self.ba1.pk}", "status": "active", "admission_type": "admitted",
                "admission_date": "01-06-2026", "step": step, "same": "on", **extra}
        if "total" in extra:
            data.pop("same")  # typing a total means the tick box was unticked
        return self.client.post(reverse("students:create"), data)

    def agreed(self, total, reason="Agreed with the father at the counter", kind="agreed", **extra):
        return {"total": total, "reason_kind": kind, "reason": reason, **extra}

    def student(self, number="A-100"):
        with tenant_scope(self.w.a):
            return Student.objects.get(admission_number=number)

    def owed(self, student):
        with tenant_scope(self.w.a):
            return accounts.summary(student, self.year)

    def agreement(self, student):
        with tenant_scope(self.w.a):
            return FeeAgreement.objects.filter(student=student).latest("agreed_at")

    def stored(self, agreement):
        with tenant_scope(self.w.a):
            return [(line.head.name, line.instalment.due_date, line.standard, line.agreed)
                    for line in FeeAgreementLine.objects.filter(agreement=agreement).select_related("head", "instalment")]

    def entries(self, student, kind):
        with tenant_scope(self.w.a):
            return sorted(Charge.objects.filter(student=student, kind=kind).values_list("amount", flat=True))

    def per_instalment(self, student):
        """What each charged instalment costs now (fee, concessions, extras), keyed by (kind of fee, due date)."""
        with tenant_scope(self.w.a):
            return {(line["label"].split(" – ")[0], line["due_date"]): line["charged"] + line["concession"]
                    for line in accounts.lines(student, self.year)}

    def decide(self, user, agreement, decision="approve", note=""):
        self.login(user)
        return self.client.post(reverse("fees:agreement_decide", args=[agreement.pk]), {"decision": decision, "note": note})

    def pay(self, student, amount):
        self.login(self.cashier)
        return self.client.post(reverse("finance:collect", args=[student.pk]),
                                {"kind": "cash", "paid_by": "Fake Parent", "step": "save", "amount": amount})


JUL, JAN = datetime.date(2026, 7, 15), datetime.date(2027, 1, 15)


class SplitRuleTests(AgreedBase):
    def test_share_is_whole_rupees_with_the_remainder_last_and_never_below_zero(self):
        self.assertEqual(agreements.share(D("20001"), [D("10000"), D("3000"), D("10000"), D("3000")]),
                         [D("7693"), D("2308"), D("7693"), D("2307")])
        self.assertEqual(agreements.share(D("0"), [D("5"), D("5")]), [D("0"), D("0")])
        self.assertEqual(agreements.share(D("-2000"), [D("1"), D("1")]), [D("-1000"), D("-1000")])
        # Rounding to the nearest rupee would leave the last part below ₹0: every other part is rounded down instead.
        self.assertEqual(agreements.share(D("2"), [D("1")] * 4), [D("0"), D("0"), D("0"), D("2")])
        for total in (D("1"), D("7"), D("25999"), D("100000")):
            parts = agreements.share(total, [D("10000"), D("3000"), D("10000"), D("3000")])
            self.assertEqual(sum(parts), total)
            self.assertTrue(all(p >= 0 and p == p.to_integral_value() for p in parts))

    def test_the_split_follows_the_fee_structure_instalments_and_optional_fees(self):
        with tenant_scope(self.w.a):
            rows = agreements.cells(self.year, self.ba1, takes={self.transport.pk})
            p = agreements.plan(year=self.year, school_class=self.ba1, takes={self.transport.pk}, basis=AGREED, total=D("20800"))
        self.assertEqual([(r["head"].name, r["instalment"].due_date, r["standard"]) for r in rows],
                         [("Tuition fee", JUL, D("10000")), ("Transport fee", JUL, D("3000")),
                          ("Tuition fee", JAN, D("10000")), ("Transport fee", JAN, D("3000"))])
        self.assertEqual([r["agreed"] for r in p["rows"]], [D("8000"), D("2400"), D("8000"), D("2400")])
        self.assertEqual((p["standard"], p["agreed"], p["split"]), (D("26000"), D("20800"), "auto"))

    def test_a_mid_year_joiner_agrees_on_the_instalments_they_are_charged(self):
        with tenant_scope(self.w.a):
            p = agreements.plan(year=self.year, school_class=self.ba1, takes={self.transport.pk},
                                joined=datetime.date(2026, 9, 20), basis=AGREED, total=D("12000"))
        self.assertEqual(p["standard"], D("13000"))  # only the second instalment
        self.assertEqual([(r["head"].name, r["agreed"]) for r in p["rows"]], [("Tuition fee", D("9231")), ("Transport fee", D("2769"))])
        self.assertEqual([i.due_date for i in p["skipped"]], [JUL])

    def test_a_total_equal_to_the_fee_structure_is_the_fee_structure(self):
        with tenant_scope(self.w.a):
            p = agreements.plan(year=self.year, school_class=self.ba1, basis=AGREED, total=D("20000"))
        self.assertEqual(p["basis"], STRUCTURE)


class AdmissionTests(AgreedBase):
    def test_ticked_the_fee_structure_is_charged_and_recorded_without_a_check_page(self):
        response = self.admit()
        student = self.student()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.entries(student, Charge.Kind.FEE), [D("10000"), D("10000")])
        self.assertEqual(self.owed(student)["owed"], D("20000"))
        a = self.agreement(student)
        self.assertEqual((a.basis, a.status, a.needs_approval, a.total_standard, a.total_agreed, a.reason),
                         (STRUCTURE, FeeAgreement.Status.APPROVED, False, D("20000"), D("20000"), ""))
        self.assertEqual(self.stored(a), [])  # nothing fixed: the student follows the fee structure
        self.assertEqual(AuditEvent.objects.get(action="fee_agreed").changes["basis"], "structure")

    def test_a_typed_total_equal_to_the_fee_structure_is_ticked_again(self):
        response = self.admit(step="check", total="20000", reason_kind="", reason="")
        self.assertEqual(response.status_code, 302)  # no check page, no reason asked
        self.assertEqual(self.agreement(self.student()).basis, STRUCTURE)

    def test_transferred_in_mid_year_pays_only_the_later_instalments_and_takes_transport(self):
        self.admit(admission_type="transferred_in", admission_date="20-09-2026", **{f"takes_{self.transport.pk}": "on"})
        student = self.student()
        with tenant_scope(self.w.a):
            self.assertEqual(student.enrolments.get().how, Enrolment.How.TRANSFERRED_IN)
            due = sorted(Charge.objects.filter(student=student).values_list("label", "amount"))
        self.assertEqual(due, [("Transport fee – Second instalment", D("3000")), ("Tuition fee – Second instalment", D("10000"))])
        self.assertEqual(self.agreement(student).total_standard, D("13000"))

    def test_a_reason_is_needed_only_when_the_total_differs(self):
        page = self.admit(step="check", **self.agreed("18000", reason="", kind=""))
        self.assertContains(page, "The agreed total differs from the fee structure: please choose why.")
        self.assertContains(page, "Please write a few words about why.")
        with tenant_scope(self.w.a):
            self.assertFalse(Student.objects.filter(admission_number="A-100").exists())
        page = self.admit(step="check", total="", reason_kind="", reason="")
        self.assertContains(page, "Type the total fee agreed for this student, or tick “Same as the fee structure”.")

    def test_within_the_limit_it_takes_effect_at_once_after_a_check_page_with_the_split(self):
        self.limit("3000")
        check = self.admit(step="check", **self.agreed("18000"))
        self.assertContains(check, "Agreed amount, split by the portal in the same proportions as the fee structure")
        self.assertContains(check, "Within the limit of ₹3,000.00 less: it takes effect at once.")
        self.assertContains(check, "₹2,000.00 less")
        self.assertContains(check, "15-01-2027")
        self.assertContains(check, "₹9,000.00")
        with tenant_scope(self.w.a):
            self.assertFalse(Student.objects.filter(admission_number="A-100").exists())  # nothing saved yet
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual((a.basis, a.split, a.status, a.needs_approval, a.total_standard, a.total_agreed, a.limit),
                         (AGREED, "auto", FeeAgreement.Status.APPROVED, False, D("20000"), D("18000"), D("3000")))
        self.assertEqual(self.stored(a), [("Tuition fee", JUL, D("10000"), D("9000")), ("Tuition fee", JAN, D("10000"), D("9000"))])
        with tenant_scope(self.w.a):
            c = Concession.objects.get(student=student)
            self.assertEqual((c.kind, c.amount, c.status, c.agreement_id), ("agreed", D("2000"), "approved", a.pk))
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-1000"), D("-1000")])
        self.assertEqual(self.owed(student)["owed"], D("18000"))
        self.assertTrue(AuditEvent.objects.filter(action="fee_agreement_approved", changes__at_once=True).exists())

    def test_the_ledger_charges_exactly_the_split_on_the_check_page(self):
        self.limit("10000")
        extra = {f"takes_{self.transport.pk}": "on"}
        check = self.admit(step="check", **self.agreed("20001"), **extra)
        for amount in ("₹7,693.00", "₹2,308.00", "₹2,307.00"):
            self.assertContains(check, amount)
        self.admit(step="save", **self.agreed("20001"), **extra)
        student = self.student()
        self.assertEqual(self.per_instalment(student), {("Tuition fee", JUL): D("7693"), ("Transport fee", JUL): D("2308"),
                                                        ("Tuition fee", JAN): D("7693"), ("Transport fee", JAN): D("2307")})
        self.assertEqual(self.owed(student)["payable"], D("20001"))

    def test_above_the_limit_it_waits_and_the_fee_structure_is_owed_until_another_person_approves(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("15000"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual(a.status, FeeAgreement.Status.WAITING)
        self.assertEqual(self.owed(student)["owed"], D("20000"))  # the fee structure meanwhile
        page = self.decide(self.w.head_a, a)  # the head agreed it, so the head cannot decide it
        self.assertContains(page, "You agreed this fee yourself.")
        self.decide(self.w.chairman, a)
        a = self.agreement(student)
        self.assertEqual((a.status, a.decided_by), (FeeAgreement.Status.APPROVED, self.w.chairman))
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-2500"), D("-2500")])
        self.assertEqual(self.owed(student)["owed"], D("15000"))

    def test_with_no_rule_saved_every_lower_total_waits(self):
        self.admit(step="save", **self.agreed("19999"))
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.WAITING)

    def test_a_higher_total_waits_unless_within_the_higher_limit(self):
        self.limit("100000")
        check = self.admit(step="check", **self.agreed("21000", kind="other", reason="Extra coaching agreed"))
        self.assertContains(check, "A higher total always waits for approval.")
        self.admit(step="save", **self.agreed("21000", kind="other", reason="Extra coaching agreed"))
        student = self.student()
        a = self.agreement(student)
        self.assertEqual((a.status, a.more), (FeeAgreement.Status.WAITING, D("1000")))
        self.decide(self.w.chairman, a)
        self.assertEqual(self.entries(student, Charge.Kind.AGREED_EXTRA), [D("500"), D("500")])
        self.assertEqual(self.owed(student)["owed"], D("21000"))
        # With a higher limit of ₹1,500 the next one takes effect at once.
        with tenant_scope(self.w.a):
            AgreedFeeRule.objects.create(effective_from=datetime.date(2026, 8, 1), approve_up_to=D("0"), higher_up_to=D("1500"))
        check = self.admit(step="check", number="A-101", **self.agreed("21500", kind="other", reason="Extra coaching"))
        self.assertContains(check, "Within the limit of ₹1,500.00 more: it takes effect at once.")
        self.admit(step="save", number="A-101", **self.agreed("21500", kind="other", reason="Extra coaching"))
        self.assertEqual(self.agreement(self.student("A-101")).status, FeeAgreement.Status.APPROVED)
        self.assertEqual(self.owed(self.student("A-101"))["owed"], D("21500"))

    def test_refusing_needs_a_note_and_changes_nothing(self):
        self.admit(step="save", **self.agreed("15000"))
        a = self.agreement(self.student())
        self.assertContains(self.decide(self.w.chairman, a, "refuse"), "Please write why it is refused.")
        self.decide(self.w.chairman, a, "refuse", note="Not agreed by the management")
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.REFUSED)
        self.assertEqual(self.owed(self.student())["owed"], D("20000"))


class ByKindTests(AgreedBase):
    def data(self, tuition, transport, total, **extra):
        return {**self.agreed(total), "advanced": "on", f"by_{self.tuition.pk}": tuition, f"by_{self.transport.pk}": transport,
                f"takes_{self.transport.pk}": "on", **extra}

    def test_the_amounts_by_kind_must_add_up_to_the_total(self):
        page = self.admit(step="check", **self.data("15000", "6000", "20000"))
        self.assertContains(page, "The amounts by kind of fee add up to ₹21,000.00. They must add up to the agreed total, ₹20,000.00.")
        with tenant_scope(self.w.a):
            self.assertFalse(Student.objects.filter(admission_number="A-100").exists())

    def test_split_by_kind_is_spread_over_each_fees_instalments(self):
        self.limit("10000")
        check = self.admit(step="check", **self.data("15001", "6000", "21001"))
        self.assertContains(check, "Agreed amount, chosen by kind of fee")
        self.admit(step="save", **self.data("15001", "6000", "21001"))
        a = self.agreement(self.student())
        self.assertEqual(a.split, "by_kind")
        self.assertEqual(self.per_instalment(self.student()), {("Tuition fee", JUL): D("7501"), ("Transport fee", JUL): D("3000"),
                                                               ("Tuition fee", JAN): D("7500"), ("Transport fee", JAN): D("3000")})


class TickBoxTests(AgreedBase):
    def part(self, user=None, **data):
        self.login(user or self.w.head_a)
        return self.client.post(reverse("students:admission_fees"), {"class_choice": f"c:{self.ba1.pk}", **data})

    def test_it_starts_ticked_with_the_standard_total(self):
        self.login(self.w.head_a)
        page = self.client.get(reverse("students:create"), {"class_choice": f"c:{self.ba1.pk}"})
        self.assertContains(page, "Same as the fee structure (₹20,000.00)")
        self.assertRegex(page.content.decode(), r'<input type="checkbox" name="same"[^>]* checked')
        self.assertContains(page, 'value="20000.00"')
        self.assertContains(page, "Advanced: split by kind of fee")

    def test_the_live_table_follows_the_class_and_optional_fees(self):
        ticked = self.part(same="on", total="20000", **{f"takes_{self.transport.pk}": "on"})
        self.assertContains(ticked, "Same as the fee structure (₹26,000.00)")
        self.assertContains(ticked, 'value="26000.00"')  # the ticked amount follows the new standard
        typed = self.part(total="18000", reason="Fake", **{f"takes_{self.transport.pk}": "on"})
        self.assertNotRegex(typed.content.decode(), r'name="same"[^>]* checked')
        self.assertContains(typed, 'value="18000')
        self.assertNotContains(typed, "please choose why")  # no errors while typing
        equal = self.part(total="20000")
        self.assertRegex(equal.content.decode(), r'name="same"[^>]* checked')  # equal to the standard: ticked again

    def test_choosing_the_class_first_shows_it_ticked(self):
        part = self.part()  # the page had no total box yet
        self.assertRegex(part.content.decode(), r'name="same"[^>]* checked')
        self.assertContains(part, 'value="20000.00"')

    def test_a_later_date_of_admission_lowers_the_standard_total(self):
        self.assertContains(self.part(same="on", admission_date="20-09-2026"), "Same as the fee structure (₹10,000.00)")

    def test_the_registrar_sees_it_ticked_and_cannot_agree_a_total(self):
        part = self.part(self.registrar)
        self.assertContains(part, "Same as the fee structure (₹20,000.00)")
        self.assertContains(part, '<input type="checkbox" checked disabled>')
        self.assertNotContains(part, 'name="total"')
        self.assertContains(part, "the accountant records it on the student's Fees tab")
        # A total sent anyway is ignored: the fee structure is charged and recorded.
        self.admit(self.registrar, step="save", **self.agreed("10000"))
        student = self.student()
        self.assertEqual(self.owed(student)["owed"], D("20000"))
        self.assertEqual(self.agreement(student).basis, STRUCTURE)
        self.assertEqual(self.client.get(reverse("fees:agree", args=[student.pk])).status_code, 403)

    def test_the_tick_box_is_large_with_words_beside_it(self):
        css = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text()
        self.assertIn(".big-check > label { display: inline-flex; align-items: center; gap: 0.75rem; "
                      "min-height: var(--target);", css)
        js = (Path(settings.BASE_DIR) / "static" / "js" / "fees.js").read_text()
        self.assertIn("p.total.readOnly = p.same.checked;", js)
        self.assertIn("if (amount(p.total) === standard && !(p.advanced && p.advanced.checked)) { p.same.checked = true; }", js)


class ChangeTests(AgreedBase):
    def change(self, user, student, total, step="save", **extra):
        self.login(user)
        data = {"step": step, **self.agreed(total, reason="Second child joined"), **extra}
        if total is None:
            data = {"step": step, "same": "on"}
        return self.client.post(reverse("fees:agree", args=[student.pk]), data)

    def test_only_the_difference_is_entered_on_the_instalments_not_yet_paid(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        first = self.agreement(student)
        self.pay(student, "9000")  # the first instalment, paid in full
        check = self.change(self.w.head_a, student, "16000", step="check")
        self.assertContains(check, "Only the difference is entered, on the instalments not yet paid in full.")
        self.change(self.w.head_a, student, "16000")
        second = self.agreement(student)
        self.assertEqual((second.status, second.replaces_id), (FeeAgreement.Status.WAITING, first.pk))
        self.assertEqual(self.owed(student)["owed"], D("9000"))  # the first total stays in force meanwhile
        tab = self.client.get(reverse("students:detail", args=[student.pk]), {"tab": "fees"})
        self.assertContains(tab, "Agreed total ₹16,000.00 is waiting for approval since ")
        self.assertContains(tab, "If it is approved, the balance becomes ₹7,000.00.")
        self.decide(self.w.chairman, second)
        with tenant_scope(self.w.a):
            first.refresh_from_db()
            self.assertEqual(first.status, FeeAgreement.Status.REPLACED)
            self.assertEqual(Concession.objects.get(agreement=first).status, Concession.Status.ENDED)
            line = FeeAgreementLine.objects.filter(agreement=first).first()
            with self.assertRaises(PermissionError):
                line.save()
            with self.assertRaises(PermissionError):
                line.delete()
        self.assertEqual(self.stored(second), [("Tuition fee", JUL, D("10000"), D("9000")), ("Tuition fee", JAN, D("10000"), D("7000"))])
        self.assertEqual(self.per_instalment(student), {("Tuition fee", JUL): D("9000"), ("Tuition fee", JAN): D("7000")})
        self.assertEqual(self.owed(student)["owed"], D("7000"))
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-2000"), D("-1000"), D("-1000")])  # only added

    def test_back_to_the_fee_structure_and_nothing_changed(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        self.assertContains(self.change(self.w.head_a, student, "18000", step="check"), "Nothing was changed.")
        self.change(self.w.head_a, student, None)
        self.assertEqual(self.agreement(student).basis, STRUCTURE)
        self.assertEqual(self.owed(student)["owed"], D("20000"))

    def test_the_accountant_changes_it_and_the_head_approves(self):
        self.admit()
        student = self.student()
        self.login(self.w.accountant_both)
        page = self.client.get(reverse("fees:agree", args=[student.pk]))
        self.assertContains(page, "The fee structure applies now.")
        self.assertContains(page, 'name="total"')
        self.assertNotContains(page, "Advanced: split by kind of fee")
        self.assertContains(self.change(self.w.accountant_both, student, "17000", step="check"), "it waits for approval")
        self.change(self.w.accountant_both, student, "17000", reason_kind="sibling")
        a = self.agreement(student)
        self.assertEqual((a.status, a.agreed_by), (FeeAgreement.Status.WAITING, self.w.accountant_both))
        self.assertEqual(self.client.get(reverse("fees:agreement_decide", args=[a.pk])).status_code, 403)
        self.decide(self.w.head_a, a)
        self.assertEqual(self.owed(student)["owed"], D("17000"))
        tab = self.client.get(reverse("students:detail", args=[student.pk]), {"tab": "fees"})
        self.assertContains(tab, "Fee structure ₹20,000.00, agreed total ₹17,000.00 (₹3,000.00 less).")
        self.assertContains(tab, "approved by head.a@example.test")

    def test_a_total_agreed_before_the_class_is_charged_follows_when_it_is_charged(self):
        self.limit("5000")
        self.change(self.w.head_a, self.asha, "16000")
        self.assertEqual(self.agreement(self.asha).status, FeeAgreement.Status.APPROVED)
        self.assertEqual(self.entries(self.asha, Charge.Kind.FEE), [])  # not charged yet
        self.charge("save")
        self.assertEqual(self.entries(self.asha, Charge.Kind.CONCESSION), [D("-2000"), D("-2000")])
        self.assertEqual(self.owed(self.asha)["owed"], D("16000"))


class FeeCorrectionTests(AgreedBase):
    def correct(self, amount):
        with tenant_scope(self.w.a):
            rate = FeeRate.objects.get(head=self.tuition)
        self.login(self.w.head_a)
        self.client.post(reverse("fees:correct", args=[rate.pk]), {"amount": amount, "reason": "Typed wrongly", "step": "save"})

    def test_a_negotiated_total_stays_fixed_and_the_fee_structure_follows(self):
        self.limit("5000")
        self.admit(step="save", **self.agreed("18000"))
        self.admit(number="A-101")  # the fee structure
        self.correct("22000")
        self.assertEqual(self.owed(self.student())["payable"], D("18000"))
        self.assertEqual(self.owed(self.student("A-101"))["payable"], D("22000"))
        self.correct("16000")  # now below the agreed total: the agreed total is still owed
        self.assertEqual(self.owed(self.student())["payable"], D("18000"))
        self.assertEqual(self.owed(self.student("A-101"))["payable"], D("16000"))


class OlderAgreementTests(AgreedBase):
    """Agreements made before the single total: one line per kind of fee, the old rule."""

    def test_an_older_agreement_still_charges_and_reads(self):
        self.admit()
        student = self.student()
        with tenant_scope(self.w.a):
            rate = FeeRate.objects.get(head=self.tuition)
            in_force = FeeAgreement.objects.get(student=student)
            older = FeeAgreement.objects.create(
                student=student, year=self.year, basis=AGREED, split="older", reason_kind="sibling", reason="Old fake",
                total_standard=D("20000"), total_agreed=D("15001"), less=D("4999"), more=D("0"), limit=D("0"),
                needs_approval=True, agreed_by=self.w.accountant_both, replaces=in_force)
            FeeAgreementLine.objects.create(agreement=older, rate=rate, head=self.tuition, standard=D("20000"), agreed=D("15001"))
        self.decide(self.w.chairman, older)
        # The old rule: ₹4,999 less, ₹2,500 off the first instalment and the rest off the last.
        self.assertEqual(self.entries(student, Charge.Kind.CONCESSION), [D("-2500"), D("-2499")])
        page = self.client.get(reverse("fees:agreement_decide", args=[older.pk]))
        self.assertEqual(page.status_code, 200)
        tab = self.client.get(reverse("students:detail", args=[student.pk]), {"tab": "fees"})
        self.assertContains(tab, "Fee structure ₹20,000.00, agreed total ₹15,001.00 (₹4,999.00 less).")
        self.assertContains(tab, "Older agreement, by kind of fee")


class PaidBeforeApprovalTests(AgreedBase):
    """The family pays the fee structure while the lower total waits; once approved, the existing money steps handle it."""

    def waiting_then_paid(self, **extra):
        self.admit(step="save", **self.agreed("15000"), **extra)
        student = self.student()
        self.login(self.cashier)
        notice = self.client.get(reverse("finance:collect", args=[student.pk]))
        self.assertContains(notice, "is waiting for approval")
        self.pay(student, "20000")  # the whole tuition of the fee structure
        self.decide(self.w.chairman, self.agreement(student))
        return student

    def test_the_extra_amount_can_be_refunded(self):
        student = self.waiting_then_paid()
        with tenant_scope(self.w.a):
            self.assertEqual(money.extra_total(student), D("5000"))
            self.assertEqual(money.refund_room(student), D("5000"))
        self.login(self.w.accountant_both)
        self.client.post(reverse("finance:refund_ask", args=[student.pk]), {"amount": "5000", "reason": "Lower total approved", "step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(list(student.refunds.values_list("amount", "status")), [(D("5000.00"), "asked")])

    def test_the_extra_amount_can_pay_another_instalment(self):
        self.limit("0")
        self.admit(step="save", **self.agreed("20800"), **{f"takes_{self.transport.pk}": "on"})  # 26,000 → 20,800
        student = self.student()
        self.pay(student, "20000")
        self.decide(self.w.chairman, self.agreement(student))
        self.login(self.w.accountant_both)
        self.client.post(reverse("finance:move_extra", args=[student.pk]), {"step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(money.extra_total(student), D("0"))
            self.assertEqual(money.still_owed(student), D("800"))


class ListTests(AgreedBase):
    LIVE = {"HTTP_HX_REQUEST": "true"}

    def test_the_concessions_page_lists_agreed_totals_and_counts_the_fee_structure(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        self.admit(step="save", number="A-101", **self.agreed("12000", kind="staff_ward", reason="Mother teaches here"))
        self.admit(step="save", number="A-102")
        self.login(self.w.head_a)
        concessions = self.client.get(reverse("fees:concessions"))
        self.assertContains(concessions, "1 fee agreed at admission is waiting for approval.")
        page = self.client.get(reverse("fees:agreed_list"), {"year": self.year.pk}, **self.LIVE)
        self.assertNotContains(page, "<html")
        self.assertContains(page, "₹2,000.00 less")
        self.assertContains(page, "₹8,000.00 less")
        self.assertContains(page, "1 agreed fee in force: ₹2,000.00 less, ₹0.00 more · 1 waiting for approval · "
                                  "1 admission at the fee structure")
        self.assertNotContains(page, "A-102")
        structure = self.client.get(reverse("fees:agreed_list"), {"year": self.year.pk, "basis": "structure"}, **self.LIVE)
        self.assertContains(structure, "A-102")
        self.assertNotContains(structure, "Mother teaches here")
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

    def test_the_limits_are_set_by_head_and_chairman_and_kept_on_each_agreement(self):
        self.login(self.w.accountant_both)
        self.assertEqual(self.client.get(reverse("fees:agreed_rule")).status_code, 403)
        self.login(self.w.head_a)
        self.client.post(reverse("fees:agreed_rule"), {"approve_up_to": "2500", "higher_up_to": "0", "effective_from": "01-08-2026"})
        self.admit(step="save", **self.agreed("18000"))
        a = self.agreement(self.student())
        self.assertEqual((a.limit, a.higher_limit, a.status), (D("2500"), D("0"), FeeAgreement.Status.APPROVED))
        self.client.post(reverse("fees:agreed_rule"), {"approve_up_to": "0", "higher_up_to": "500", "effective_from": "05-08-2026"})
        self.assertEqual(self.agreement(self.student()).limit, D("2500"))  # an earlier agreement keeps its limit
        self.assertContains(self.client.get(reverse("fees:agreed_rule")), "A higher total up to ₹500.00 more takes effect at once.")


class ThreeFiguresTests(AgreedBase):
    """Total payable, paid so far and balance agree on the Fees tab, the Collect fees header and Fees due."""

    def test_the_three_figures_agree_everywhere(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("18000"))
        student = self.student()
        self.pay(student, "5000")
        s = self.owed(student)
        self.assertEqual((s["payable"], s["paid"], s["balance"]), (D("18000"), D("5000"), D("13000")))
        self.login(self.w.head_a)
        tab = self.client.get(reverse("students:detail", args=[student.pk]), {"tab": "fees"})
        collect = self.client.get(reverse("finance:collect", args=[student.pk]))
        for page in (tab, collect):
            self.assertContains(page, "Total payable")
            self.assertContains(page, "Paid so far")
            self.assertContains(page, "<span>Balance</span><strong>₹13,000.00</strong>", html=False)
        due = self.client.get(reverse("fees:due"), {"by": "31-03-2027"})
        row = {r.full_name: r for r in due.context["rows"]}["Neha Fakename"]
        self.assertEqual((row.payable, row.paid_total, row.balance), (D("18000"), D("5000"), D("13000")))
        xlsx = self.client.get(reverse("fees:due"), {"by": "31-03-2027", "download": "xlsx"})
        import io

        from openpyxl import load_workbook

        sheet = load_workbook(io.BytesIO(xlsx.content)).active
        self.assertEqual([c.value for c in sheet[1]][5:8], ["Total payable", "Paid so far", "Balance"])
        neha = next(r for r in sheet.iter_rows(values_only=True) if r[3] == "Neha Fakename")
        self.assertEqual([float(v) for v in neha[5:8]], [18000.0, 5000.0, 13000.0])

    def test_while_waiting_collect_fees_shows_the_balance_if_approved(self):
        self.admit(step="save", **self.agreed("15000"))
        student = self.student()
        self.login(self.cashier)
        page = self.client.get(reverse("finance:collect", args=[student.pk]))
        self.assertContains(page, "<span>Balance</span><strong>₹20,000.00</strong>", html=False)  # the fee structure meanwhile
        self.assertContains(page, "If it is approved, the balance becomes ₹15,000.00.")
        self.assertContains(page, "take only what the family agreed to pay")


class FirstDepositTests(AgreedBase):
    """After saving an admission, a person who collects fees goes to Collect fees; the deposit is a normal receipt."""

    def test_the_head_goes_to_collect_fees_and_the_deposit_is_a_normal_receipt(self):
        from apps.finance.models import Payment, Receipt

        response = self.admit()
        student = self.student()
        collect_url = f"{reverse('finance:collect', args=[student.pk])}?after=admission"
        self.assertRedirects(response, collect_url, fetch_redirect_response=False)
        page = self.client.get(collect_url)
        self.assertContains(page, "Take the first payment now, or open the student&#x27;s page.")
        self.assertContains(page, "Not now: open the student's page")
        self.assertContains(page, '<input type="hidden" name="after" value="admission">')
        check = self.client.post(reverse("finance:collect", args=[student.pk]),
                                 {"kind": "cash", "paid_by": "Fake Parent", "step": "check", "amount": "5000", "after": "admission"})
        self.assertContains(check, '<input type="hidden" name="after" value="admission">')
        saved = self.client.post(reverse("finance:collect", args=[student.pk]),
                                 {"kind": "cash", "paid_by": "Fake Parent", "step": "save", "amount": "5000", "after": "admission"})
        with tenant_scope(self.w.a):
            receipt = Receipt.objects.get(payment__student=student)
            self.assertEqual((receipt.payment.amount, receipt.payment.kind, receipt.payment.collected_by),
                             (D("5000"), Payment.Kind.CASH, self.w.head_a))
        self.assertRedirects(saved, f"{reverse('finance:receipt', args=[receipt.pk])}?new=1&after=admission",
                             fetch_redirect_response=False)
        self.assertContains(self.client.get(saved["Location"]), "Add the next student")
        self.assertEqual(self.owed(student)["balance"], D("15000"))

    def test_without_a_deposit_the_admission_is_saved_and_others_go_to_the_student(self):
        self.admit(step="save", number="A-100")  # no payment taken: nothing else needed
        self.assertEqual(self.owed(self.student())["paid"], D("0"))
        response = self.admit(self.registrar, number="A-101")  # the registrar does not collect fees
        self.assertRedirects(response, reverse("students:detail", args=[self.student("A-101").pk]))
        response = self.admit(then="next", number="A-102")  # "Save and add the next student" still opens the next form
        self.assertTrue(response["Location"].startswith(reverse("students:create")))
