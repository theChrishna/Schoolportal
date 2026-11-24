"""
Rules that need a different person (apps/core/same_person.py): they hold for everyone, and only the platform admin
in full access mode goes past them, by ticking "I confirm I am doing this on purpose", which is logged.
"""

import datetime

from django.test import override_settings
from django.urls import reverse

from apps.core import same_person
from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.core.tests.test_full_access import mark_demo
from apps.fees.models import FeeAgreement
from apps.fees.tests.test_agreed_fee import AgreedBase
from apps.finance.models import CashClose
from apps.finance.tests.test_8c import CashCloseBase
from apps.staff.models import Leave, StaffMember
from apps.staff.tests.test_leave import LeaveBase

FULL = override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])
TICK = {same_person.FIELD: "1"}


class AdminMixin:
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        mark_demo(cls.w.group)

    def as_admin(self):
        self.client.force_login(self.w.platform)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def overrides(self):
        return AuditEvent.objects.filter(action="same_person_rule_overridden")

    def assert_override_logged(self, rule, count=1):
        self.assertEqual(self.overrides().count(), count)
        event = self.overrides().latest("occurred_at")
        self.assertEqual((event.actor, event.changes["rule"], event.full_access), (self.w.platform, rule, True))


@FULL
class AgreedFeeTests(AdminMixin, AgreedBase):
    """Rule AGREED_FEE: apps/fees/agreements.py decision_refusal."""

    def admin_agrees(self):
        self.limit("3000")
        self.as_admin()
        data = {"admission_number": "A-100", "full_name": "Neha Fakename", "date_of_birth": "01-05-2008",
                "class_choice": f"c:{self.ba1.pk}", "status": "active", "admission_type": "admitted",
                "admission_date": "01-06-2026", "step": "save", **self.agreed("15000")}
        self.client.post(reverse("students:create"), data)
        agreement = self.agreement(self.student())
        self.assertEqual((agreement.status, agreement.agreed_by), (FeeAgreement.Status.WAITING, self.w.platform))
        return agreement

    def test_admin_approves_their_own_agreed_fee_only_with_the_tick(self):
        agreement = self.admin_agrees()
        url = reverse("fees:agreement_decide", args=[agreement.pk])
        page = self.client.get(url)
        self.assertContains(page, "This needs a different person.")
        self.assertContains(page, "I confirm I am doing this on purpose")
        refused = self.client.post(url, {"decision": "approve"})
        self.assertContains(refused, "You agreed this fee yourself.")
        self.assertContains(refused, "In full access mode you may still go ahead")
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.WAITING)
        self.assertFalse(self.overrides().exists())

        self.client.post(url, {"decision": "approve", **TICK})
        agreement = self.agreement(self.student())
        self.assertEqual((agreement.status, agreement.decided_by), (FeeAgreement.Status.APPROVED, self.w.platform))
        self.assert_override_logged(same_person.AGREED_FEE)
        self.assertEqual(self.overrides().get().changes["decision"], "approved")

    def test_admin_refuses_their_own_agreed_fee_only_with_the_tick(self):
        agreement = self.admin_agrees()
        url = reverse("fees:agreement_decide", args=[agreement.pk])
        self.client.post(url, {"decision": "refuse", "note": "Fake reason"})
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.WAITING)
        self.client.post(url, {"decision": "refuse", "note": "Fake reason", **TICK})
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.REFUSED)
        self.assert_override_logged(same_person.AGREED_FEE)

    def test_the_head_is_still_refused_even_with_the_tick(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("15000"))
        agreement = self.agreement(self.student())
        page = self.client.post(reverse("fees:agreement_decide", args=[agreement.pk]), {"decision": "approve", **TICK})
        self.assertContains(page, "You agreed this fee yourself.")
        self.assertNotContains(page, "I confirm I am doing this on purpose")
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.WAITING)
        self.assertFalse(self.overrides().exists())

    def test_another_persons_agreed_fee_needs_no_tick(self):
        self.limit("3000")
        self.admit(step="save", **self.agreed("15000"))  # agreed by the head
        self.as_admin()
        url = reverse("fees:agreement_decide", args=[self.agreement(self.student()).pk])
        self.assertNotContains(self.client.get(url), "I confirm I am doing this on purpose")
        self.client.post(url, {"decision": "approve"})
        self.assertEqual(self.agreement(self.student()).status, FeeAgreement.Status.APPROVED)
        self.assertFalse(self.overrides().exists())


@FULL
class CashCountTests(AdminMixin, CashCloseBase):
    """Rule CASH_COUNT: apps/finance/cash.py count_refusal."""

    def admin_hands_over(self):
        self.as_admin()
        self.client.post(reverse("finance:collect", args=[self.asha.pk]),
                         {"kind": "cash", "paid_by": "Fake Parent", "step": "save", "amount": "700"})
        self.client.post(reverse("finance:hand_over"), {"handed_over": "700", "note": "", "step": "save"})
        close = self.close()
        self.assertEqual(close.handed_by, self.w.platform)
        return close

    def test_admin_counts_their_own_cash_only_with_the_tick(self):
        close = self.admin_hands_over()
        self.assertContains(self.client.get(reverse("finance:cash_closes")), reverse("finance:cash_count", args=[close.pk]))
        url = reverse("finance:cash_count", args=[close.pk])
        page = self.client.get(url)
        self.assertContains(page, "You handed over this cash yourself.")
        self.assertContains(page, "I confirm I am doing this on purpose")
        check = self.client.post(url, {"counted": "700", "note": "", "step": "check"})
        self.assertContains(check, "Tick this box to count cash you handed over yourself.")
        self.client.post(url, {"counted": "700", "note": "", "step": "save"})
        self.assertEqual(self.close().status, CashClose.Status.SUBMITTED)

        check = self.client.post(url, {"counted": "700", "note": "", "step": "check", "on_purpose": "on"})
        self.assertContains(check, "Yes, the cash is counted")
        self.assertContains(check, 'name="on_purpose" value="True"')  # kept through the check page
        self.client.post(url, {"counted": "700", "note": "", "step": "save", "on_purpose": "True"})
        close = self.close()
        self.assertEqual((close.status, close.counted_by), (CashClose.Status.COUNTED, self.w.platform))
        self.assert_override_logged(same_person.CASH_COUNT)

    def test_an_accountant_is_still_refused_even_with_the_tick(self):
        self.collect(self.w.accountant_both, self.asha, amount="700")
        self.hand_over(self.w.accountant_both, "700")
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        url = reverse("finance:cash_count", args=[self.close().pk])
        refused = self.client.post(url, {"counted": "700", "note": "", "step": "save", **TICK}, follow=True)
        self.assertContains(refused, "someone else must count it")
        self.assertEqual(self.close().status, CashClose.Status.SUBMITTED)
        self.assertFalse(self.overrides().exists())


@FULL
class OwnLeaveTests(AdminMixin, LeaveBase):
    """Rule OWN_LEAVE: apps/staff/leave.py decision_refusal."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with tenant_scope(cls.w.a):
            cls.admin_staff = StaffMember.objects.create(staff_number="S-9", full_name="Admin Fakename",
                                                         joining_date=datetime.date(2020, 1, 1), user=cls.w.platform)

    def setUp(self):
        super().setUp()  # signed in as HR, who adds the leave
        self.add(self.admin_staff, self.lwp, datetime.date(2026, 11, 20))
        self.own = self.leave(self.admin_staff)

    def test_admin_approves_their_own_leave_only_with_the_tick(self):
        self.as_admin()
        url = reverse("staff:leave_approve", args=[self.own.pk])
        page = self.client.get(url)
        self.assertContains(page, "This needs a different person.")
        self.assertContains(page, "Yes, approve the leave")
        refused = self.client.post(url, {})
        self.assertContains(refused, "This is your own leave.")
        self.assertEqual(self.leave(self.admin_staff).status, Leave.Status.WAITING)
        self.client.post(url, TICK)
        item = self.leave(self.admin_staff)
        self.assertEqual((item.status, item.decided_by), (Leave.Status.APPROVED, self.w.platform))
        self.assert_override_logged(same_person.OWN_LEAVE)

    def test_admin_refuses_their_own_leave_only_with_the_tick(self):
        self.as_admin()
        url = reverse("staff:leave_refuse", args=[self.own.pk])
        self.assertContains(self.client.get(url), "I confirm I am doing this on purpose")
        self.client.post(url, {"reason": "Fake reason"})
        self.assertEqual(self.leave(self.admin_staff).status, Leave.Status.WAITING)
        self.client.post(url, {"reason": "Fake reason", "on_purpose": "on"})
        self.assertEqual(self.leave(self.admin_staff).status, Leave.Status.REFUSED)
        self.assert_override_logged(same_person.OWN_LEAVE)

    def test_the_head_is_still_refused_even_with_the_tick(self):
        self.add(self.head_staff, self.cl, datetime.date(2026, 11, 20))
        own = self.leave(self.head_staff)
        self.client.force_login(self.w.head_a)
        page = self.client.post(reverse("staff:leave_approve", args=[own.pk]), {"not_own": "1", **TICK})
        self.assertContains(page, "This is your own leave.")
        self.assertNotContains(page, "In full access mode")
        self.client.post(reverse("staff:leave_refuse", args=[own.pk]), {"reason": "No", **TICK})
        self.assertEqual(self.leave(self.head_staff).status, Leave.Status.WAITING)
        self.assertFalse(self.overrides().exists())


class OffTests(AdminMixin, LeaveBase):
    """With the setting off, the platform admin cannot even open the page."""

    def test_admin_cannot_decide_leave(self):
        with tenant_scope(self.w.a):
            item = Leave.objects.create(staff=self.meena, leave_type=self.cl, leave_year=self.year,
                                        start=datetime.date(2026, 11, 20), end=datetime.date(2026, 11, 20), days=1)
        self.client.force_login(self.w.platform)
        self.assertIn(self.client.post(reverse("staff:leave_approve", args=[item.pk]), TICK).status_code, (302, 403))
        self.assertEqual(Leave.objects.model.unscoped.get(pk=item.pk).status, Leave.Status.WAITING)
