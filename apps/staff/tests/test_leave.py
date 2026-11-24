"""Leave (step 12c): kinds of leave, leave year, opening balances, adding, approving (never your own), cancelling."""

import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.staff import leave as rules
from apps.staff.models import (AttendanceChange, AttendanceStatus, Holiday, JobKind, Leave, LeaveEntry, LeaveType, LeaveYear,
                               StaffAttendance, StaffMember)

D = datetime.date
TODAY = D(2026, 11, 10)  # FAKE "today": a Tuesday. Default week: Monday to Saturday, Sunday off.


def _today(day):
    return mock.patch("django.utils.timezone.localdate", return_value=day)


class LeaveBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            make = lambda n, name, **kw: StaffMember.objects.create(staff_number=n, full_name=name, joining_date=D(2020, 1, 1), **kw)
            cls.meena = make("S-1", "Meena Fakename")
            cls.ravi = make("S-2", "Ravi Fakename", job_kind=JobKind.CONTRACT)
            # The head is also on the staff list; their login is linked to their staff record.
            cls.head_staff = make("S-3", "Head Fakename", user=cls.w.head_a)
            cls.year = LeaveYear.objects.create(start_date=D(2026, 1, 1), end_date=D(2026, 12, 31), is_current=True)
            for kind in rules.USUAL_KINDS:
                LeaveType.objects.create(**kind)
            cls.cl = LeaveType.objects.get(code="CL")
            cls.el = LeaveType.objects.get(code="EL")
            cls.lwp = LeaveType.objects.get(code="LWP")
            for s in (cls.meena, cls.ravi, cls.head_staff):
                LeaveEntry.objects.create(staff=s, leave_type=cls.cl, leave_year=cls.year, kind=LeaveEntry.Kind.OPENING, days=5)
            LeaveEntry.objects.create(staff=cls.meena, leave_type=cls.el, leave_year=cls.year, kind=LeaveEntry.Kind.OPENING, days=50)
        with tenant_scope(cls.w.b):
            other = StaffMember.objects.create(staff_number="S-1", full_name="Otherinst Fakename", joining_date=D(2020, 1, 1))
            year = LeaveYear.objects.create(start_date=D(2026, 1, 1), end_date=D(2026, 12, 31), is_current=True)
            cls.other_leave = Leave.objects.create(staff=other, leave_type=LeaveType.objects.create(code="CL", name="Casual leave"),
                                                   leave_year=year, start=TODAY, end=TODAY, days=1)

    def setUp(self):
        patcher = _today(TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.w.hr_a)

    def add(self, staff, kind, start, end="", step="save", **extra):
        return self.client.post(reverse("staff:leave_add"), {
            "staff": staff.pk, "leave_type": kind.pk, "start": start.strftime("%d-%m-%Y"),
            "end": end.strftime("%d-%m-%Y") if end else "", "reason": "Family function", "step": step, **extra})

    def leave(self, staff):
        with tenant_scope(self.w.a):
            return Leave.objects.filter(staff=staff).select_related("leave_type", "staff").latest("created_at")

    def left(self, staff, kind):
        with tenant_scope(self.w.a):
            return rules.balance(staff, kind, self.year)


class SetupTests(LeaveBase):
    def test_kinds_of_leave_year_and_opening_balances_are_for_head_and_chairman(self):
        for name in ("staff:leave_kinds", "staff:leave_year", "staff:leave_opening"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)  # HR
            self.client.force_login(self.w.head_a)
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
            self.client.force_login(self.w.hr_a)

    def test_the_usual_kinds_are_added_after_a_check_page(self):
        with tenant_scope(self.w.a):
            Leave.objects.all().delete()
            LeaveEntry.objects.all()._raw_delete(LeaveEntry.objects.db)
            LeaveType.objects.all().delete()
        self.client.force_login(self.w.head_a)
        check = self.client.post(reverse("staff:leave_kinds"), {"step": "usual_check"})
        self.assertContains(check, "Add the usual kinds of leave?")
        with tenant_scope(self.w.a):
            self.assertFalse(LeaveType.objects.exists())
        self.client.post(reverse("staff:leave_kinds"), {"step": "usual_save"})
        with tenant_scope(self.w.a):
            self.assertEqual(sorted(LeaveType.objects.values_list("code", flat=True)), ["CL", "EL", "LWP", "MAT", "ML"])
            el = LeaveType.objects.get(code="EL")
            self.assertEqual((el.days_per_year, el.carry_forward_max, el.permanent_only), (15, 45, True))
            self.assertIsNone(LeaveType.objects.get(code="LWP").days_per_year)
            mat = LeaveType.objects.get(code="MAT")
            self.assertEqual((mat.days_per_year, mat.max_per_leave), (None, 182))

    def test_a_kind_of_leave_code_is_unique_here(self):
        self.client.force_login(self.w.head_a)
        page = self.client.post(reverse("staff:leave_kind_add"), {"code": "cl", "name": "Casual again", "days_per_year": "12"})
        self.assertContains(page, "Another kind of leave already has this code.")
        self.client.post(reverse("staff:leave_kind_add"), {"code": "sl", "name": "Study leave", "days_per_year": "5",
                                                           "half_days": "on", "paid": "on", "is_active": "on"})
        with tenant_scope(self.w.a):
            self.assertTrue(LeaveType.objects.filter(code="SL", days_per_year=5).exists())

    def test_the_first_leave_year_is_set_up_after_a_check_page(self):
        with tenant_scope(self.w.a):
            Leave.objects.all().delete()
            LeaveEntry.objects.all()._raw_delete(LeaveEntry.objects.db)
            LeaveYear.objects.all().delete()
        self.client.force_login(self.w.head_a)
        check = self.client.post(reverse("staff:leave_year"), {"start": "01-01-2026", "step": "first_check"})
        self.assertContains(check, "Set up the leave year 01-01-2026 to 31-12-2026?")
        self.client.post(reverse("staff:leave_year"), {"start": "01-01-2026", "step": "first_save"})
        with tenant_scope(self.w.a):
            year = LeaveYear.objects.get()
            self.assertEqual((year.end_date, year.is_current), (D(2026, 12, 31), True))
            self.assertFalse(LeaveEntry.objects.exists())  # no days given: opening balances are typed

    def test_opening_balances_change_only_the_typed_lines_after_a_check_page(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("staff:leave_opening"), {"kind": self.cl.pk})
        self.assertContains(page, 'name="days_%s" value="5"' % self.meena.pk)
        data = {"kind": self.cl.pk, f"days_{self.meena.pk}": "7.5", f"days_{self.ravi.pk}": "5", f"days_{self.head_staff.pk}": "5"}
        check = self.client.post(reverse("staff:leave_opening"), {**data, "step": "check"})
        self.assertEqual(len(check.context["changes"]), 1)
        self.assertContains(check, "5 → <strong>7.5</strong>")
        self.assertEqual(self.left(self.meena, self.cl), 5)
        self.client.post(reverse("staff:leave_opening"), {**data, "step": "save"})
        self.assertEqual(self.left(self.meena, self.cl), Decimal("7.5"))
        bad = self.client.post(reverse("staff:leave_opening"), {**data, f"days_{self.ravi.pk}": "2.3", "step": "check"})
        self.assertContains(bad, "Ravi Fakename: write whole or half days")
        self.assertTrue(AuditEvent.objects.filter(action="leave_opening_balances").exists())

    def test_permanent_only_leave_is_not_offered_to_contract_staff(self):
        with tenant_scope(self.w.a):
            names = [line["staff"].full_name for line in rules.opening_lines(self.el, self.year)]
        self.assertNotIn("Ravi Fakename", names)


class AddTests(LeaveBase):
    def test_holidays_and_weekly_days_off_are_not_counted_and_nothing_is_saved_before_the_check(self):
        with tenant_scope(self.w.a):
            Holiday.objects.create(day=D(2026, 11, 16), name="Fake holiday")
        # Friday 13 to Monday 16: Friday, Saturday (working), Sunday off, Monday holiday → 2 days.
        check = self.add(self.meena, self.cl, D(2026, 11, 13), D(2026, 11, 16), step="check")
        self.assertContains(check, "Leave days: 2 (holidays and weekly days off are not counted)")
        self.assertContains(check, "Casual leave left before this leave: 5 days. After it: 3 days.")
        with tenant_scope(self.w.a):
            self.assertFalse(Leave.objects.filter(staff=self.meena).exists())
        self.add(self.meena, self.cl, D(2026, 11, 13), D(2026, 11, 16))
        item = self.leave(self.meena)
        self.assertEqual((item.days, item.status, item.entered_by), (2, Leave.Status.WAITING, self.w.hr_a))
        self.assertEqual(self.left(self.meena, self.cl), 5)  # only an approved leave takes days

    def test_not_enough_days_overlap_and_half_day_rules(self):
        self.assertContains(self.add(self.meena, self.cl, D(2026, 11, 11), D(2026, 11, 18), step="check"), "Not enough Casual leave left")
        self.add(self.meena, self.cl, D(2026, 11, 11), D(2026, 11, 12))
        self.assertContains(self.add(self.meena, self.cl, D(2026, 11, 12), step="check"), "already has leave from 11-11-2026")
        # The 2 days waiting count against the 5 left.
        self.assertContains(self.add(self.meena, self.cl, D(2026, 11, 19), D(2026, 11, 23), step="check"),
                            "of which 2 are waiting for approval")
        self.assertContains(self.add(self.meena, self.el, D(2026, 11, 20), step="check", half="first"),
                            "Earned leave cannot be taken for half a day.")
        self.add(self.ravi, self.cl, D(2026, 11, 20), half="second")
        self.assertEqual(self.leave(self.ravi).days, Decimal("0.5"))
        self.assertContains(self.add(self.ravi, self.el, D(2026, 11, 23), step="check"), "Earned leave is for permanent staff only.")

    def test_maternity_leave_has_a_limit_per_leave_not_a_yearly_balance(self):
        with tenant_scope(self.w.a):
            mat = LeaveType.objects.get(code="MAT")
        self.assertContains(self.add(self.meena, mat, D(2026, 11, 11), D(2026, 12, 20), step="check"), "Leave days: 34")
        with tenant_scope(self.w.a):
            LeaveType.objects.filter(pk=mat.pk).update(max_per_leave=10)
        self.assertContains(self.add(self.meena, mat, D(2026, 11, 11), D(2026, 12, 20), step="check"),
                            "Maternity leave is at most 10 days for one leave.")

    def test_leave_without_pay_has_no_limit_and_outside_the_leave_year_is_refused(self):
        self.add(self.ravi, self.lwp, D(2026, 11, 11), D(2026, 11, 30))
        self.assertEqual(self.leave(self.ravi).leave_type, self.lwp)
        self.assertContains(self.add(self.meena, self.lwp, D(2026, 12, 30), D(2027, 1, 2), step="check"),
                            "inside the current leave year")
        self.assertContains(self.add(self.meena, self.lwp, D(2026, 9, 1), step="check"),
                            "Leave from before 01-10-2026 can no longer be added.")

    def test_only_hr_head_and_chairman_add_leave_and_others_see_nothing(self):
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.get(reverse("staff:leave_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("staff:leave_list")).status_code, 403)
        self.client.force_login(self.w.hr_a)
        self.assertEqual(self.client.get(reverse("staff:leave_detail", args=[self.other_leave.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("staff:leave_approve", args=[self.other_leave.pk])).status_code, 403)
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.post(reverse("staff:leave_approve", args=[self.other_leave.pk]), {"not_own": "1"}).status_code, 404)

    def test_the_staff_page_shows_balances_and_leave(self):
        self.add(self.meena, self.cl, D(2026, 11, 11))
        page = self.client.get(reverse("staff:detail", args=[self.meena.pk]), {"tab": "leave"})
        self.assertContains(page, "Leave in 2026")
        lines = {b["type"].code: b for b in page.context["balances"]}
        self.assertEqual((lines["CL"]["opening"], lines["CL"]["waiting"], lines["CL"]["left"]), (5, 1, 5))
        self.assertNotIn("EL", {b["type"].code for b in self.client.get(
            reverse("staff:detail", args=[self.ravi.pk]), {"tab": "leave"}).context["balances"]})


class ApproveTests(LeaveBase):
    def setUp(self):
        super().setUp()
        self.add(self.meena, self.cl, D(2026, 11, 9), D(2026, 11, 11))  # Monday to Wednesday, 3 days
        self.item = self.leave(self.meena)
        with tenant_scope(self.w.a):
            StaffAttendance.objects.create(staff=self.meena, day=D(2026, 11, 9), status=AttendanceStatus.ABSENT)

    def login(self, user):
        self.client.force_login(user)
        if user == self.w.chairman:
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def approve(self, user, item=None, **data):
        self.login(user)
        return self.client.post(reverse("staff:leave_approve", args=[(item or self.item).pk]), data)

    def test_hr_cannot_approve(self):
        self.assertEqual(self.client.get(reverse("staff:leave_approve", args=[self.item.pk])).status_code, 403)
        self.assertEqual(self.approve(self.w.hr_a).status_code, 403)

    def test_approving_takes_the_days_and_marks_attendance(self):
        page = self.approve(self.w.head_a)
        self.assertRedirects(page, self.item.get_absolute_url())
        item = self.leave(self.meena)
        self.assertEqual((item.status, item.decided_by, item.approver_not_linked), (Leave.Status.APPROVED, self.w.head_a, False))
        self.assertEqual(self.left(self.meena, self.cl), 2)
        with tenant_scope(self.w.a):
            marks = {a.day: (a.status, a.source) for a in StaffAttendance.objects.filter(staff=self.meena)}
            self.assertEqual(marks[D(2026, 11, 9)], ("on_leave", "leave"))
            self.assertEqual(marks[D(2026, 11, 11)], ("on_leave", "leave"))  # a future day too
            change = AttendanceChange.objects.get(staff=self.meena)  # the earlier day changed from absent: kept
            self.assertEqual((change.from_status, change.to_status), ("absent", "on_leave"))
        event = AuditEvent.objects.get(action="leave_approved")
        self.assertEqual(event.changes["approver_linked"], True)
        # Approved once only.
        self.assertContains(self.approve(self.w.head_a), "no longer waiting for approval")
        self.assertEqual(self.left(self.meena, self.cl), 2)

    def test_leave_marks_cannot_be_changed_on_the_attendance_page(self):
        self.approve(self.w.head_a)
        self.client.force_login(self.w.hr_a)
        self.client.post(reverse("staff:attendance"), {"day": "09-11-2026", "step": "save", "reason": "Came after all",
                                                       f"status_{self.meena.pk}": "present"})
        with tenant_scope(self.w.a):
            self.assertEqual(StaffAttendance.objects.get(staff=self.meena, day=D(2026, 11, 9)).status, "on_leave")

    def test_nobody_approves_their_own_leave(self):
        self.client.force_login(self.w.hr_a)
        self.add(self.head_staff, self.cl, D(2026, 11, 20))
        own = self.leave(self.head_staff)
        page = self.client.get(reverse("staff:leave_approve", args=[own.pk]))
        self.assertEqual(page.status_code, 403)  # HR
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("staff:leave_approve", args=[own.pk]))
        self.assertContains(page, "This is your own leave.")
        self.assertNotContains(page, "Yes, approve the leave")
        self.assertContains(self.approve(self.w.head_a, own, not_own="1"), "This is your own leave.")
        self.client.post(reverse("staff:leave_refuse", args=[own.pk]), {"reason": "No"})
        self.assertEqual(self.leave(self.head_staff).status, Leave.Status.WAITING)
        # The chairman approves the head's leave.
        self.approve(self.w.chairman, own, not_own="1")
        self.assertEqual(self.leave(self.head_staff).status, Leave.Status.APPROVED)

    def test_same_email_counts_as_own_leave_even_without_a_link(self):
        with tenant_scope(self.w.a):
            StaffMember.objects.filter(pk=self.meena.pk).update(email="Chairman@example.test")
        page = self.approve(self.w.chairman, not_own="1")
        self.assertContains(page, "This is your own leave.")

    def test_a_login_not_linked_must_confirm_it_is_not_their_own_leave(self):
        self.login(self.w.chairman)
        page = self.client.get(reverse("staff:leave_approve", args=[self.item.pk]))
        self.assertContains(page, "Your login is not linked to a staff record of this institute.")
        self.assertContains(page, 'name="not_own"')
        refused = self.approve(self.w.chairman)
        self.assertContains(refused, "Please tick the box to confirm that this is not your own leave.")
        self.assertEqual(self.leave(self.meena).status, Leave.Status.WAITING)
        self.approve(self.w.chairman, not_own="1")
        item = self.leave(self.meena)
        self.assertEqual((item.status, item.approver_not_linked), (Leave.Status.APPROVED, True))
        self.assertEqual(AuditEvent.objects.get(action="leave_approved").changes["approver_linked"], False)
        self.client.force_login(self.w.hr_a)
        self.assertContains(self.client.get(item.get_absolute_url()), "they confirmed it was not their own leave")

    def test_a_linked_approver_sees_no_warning(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("staff:leave_approve", args=[self.item.pk]))
        self.assertNotContains(page, "Your login is not linked")
        self.assertContains(page, "Yes, approve the leave")

    def test_refusing_needs_a_reason_and_takes_nothing(self):
        self.client.force_login(self.w.head_a)
        self.assertContains(self.client.post(reverse("staff:leave_refuse", args=[self.item.pk]), {"reason": ""}), "Please fill this in.")
        self.client.post(reverse("staff:leave_refuse", args=[self.item.pk]), {"reason": "Exams that week"})
        item = self.leave(self.meena)
        self.assertEqual((item.status, item.decision_note), (Leave.Status.REFUSED, "Exams that week"))
        self.assertEqual(self.left(self.meena, self.cl), 5)

    def test_cancelling_gives_the_days_back_only_before_the_leave_starts(self):
        self.approve(self.w.head_a)
        self.client.force_login(self.w.hr_a)
        page = self.client.get(reverse("staff:leave_cancel", args=[self.item.pk]))
        self.assertRedirects(page, self.item.get_absolute_url(), fetch_redirect_response=False)  # started on 09-11
        self.add(self.meena, self.cl, D(2026, 11, 20))
        later = self.leave(self.meena)
        self.approve(self.w.head_a, later)
        self.assertEqual(self.left(self.meena, self.cl), 1)
        self.client.force_login(self.w.hr_a)
        self.client.post(reverse("staff:leave_cancel", args=[later.pk]), {"reason": "Plans changed"})
        self.assertEqual(self.leave(self.meena).status, Leave.Status.CANCELLED)
        self.assertEqual(self.left(self.meena, self.cl), 2)
        with tenant_scope(self.w.a):
            self.assertFalse(StaffAttendance.objects.filter(staff=self.meena, day=D(2026, 11, 20)).exists())
            kinds = list(LeaveEntry.objects.filter(leave=later).values_list("kind", flat=True))
        self.assertEqual(kinds, ["taken", "returned"])

    def test_half_day_leave_marks_a_half_day(self):
        self.client.force_login(self.w.hr_a)
        self.add(self.ravi, self.cl, D(2026, 11, 12), half="first")
        self.approve(self.w.head_a, self.leave(self.ravi))
        with tenant_scope(self.w.a):
            mark = StaffAttendance.objects.get(staff=self.ravi, day=D(2026, 11, 12))
        self.assertEqual((mark.status, mark.source, mark.note), ("half_day", "leave", "CL ½"))
        self.assertEqual(self.left(self.ravi, self.cl), Decimal("4.5"))


class YearTests(LeaveBase):
    def test_share_for_joining_during_the_year(self):
        year = LeaveYear(start_date=D(2026, 1, 1), end_date=D(2026, 12, 31))
        cl, ml = LeaveType(days_per_year=12), LeaveType(days_per_year=10)
        self.assertEqual(rules.joining_share(cl, D(2026, 6, 15), year), 6)  # July to December
        self.assertEqual(rules.joining_share(cl, D(2026, 6, 1), year), 7)  # June counts
        self.assertEqual(rules.joining_share(ml, D(2026, 3, 1), year), Decimal("8.5"))  # 8.33 → 8.5
        self.client.post(reverse("staff:create"), {"staff_number": "S-9", "full_name": "New Fakename", "job_kind": "permanent",
                                                   "joining_date": "15-06-2026"})
        with tenant_scope(self.w.a):
            new = StaffMember.objects.get(staff_number="S-9")
            given = {e.leave_type.code: e.days for e in LeaveEntry.objects.filter(staff=new).select_related("leave_type")}
        self.assertEqual(given, {"CL": 6, "EL": Decimal("7.5"), "ML": 5})  # maternity leave is not a yearly balance

    def test_the_new_year_starts_only_from_its_first_day_and_carries_forward_within_the_limits(self):
        self.client.force_login(self.w.head_a)
        page = self.client.get(reverse("staff:leave_year"))
        self.assertContains(page, "This can be done on or after 01-01-2027.")
        self.client.post(reverse("staff:leave_year"), {"step": "next_save"})
        with tenant_scope(self.w.a):
            self.assertEqual(LeaveYear.objects.count(), 1)
        with _today(D(2027, 1, 2)):
            page = self.client.get(reverse("staff:leave_year"))
            self.assertContains(page, "Yes, start the new leave year from 01-01-2027")
            self.client.post(reverse("staff:leave_year"), {"step": "next_save"})
        with tenant_scope(self.w.a):
            new = LeaveYear.objects.get(is_current=True)
            self.assertEqual((new.start_date, new.end_date), (D(2027, 1, 1), D(2027, 12, 31)))
            mine = {(e.leave_type.code, e.kind): e.days for e in LeaveEntry.objects.filter(staff=self.meena, leave_year=new)
                    .select_related("leave_type")}
            ravi = {(e.leave_type.code, e.kind) for e in LeaveEntry.objects.filter(staff=self.ravi, leave_year=new).select_related("leave_type")}
        self.assertEqual(mine[("CL", "yearly")], 12)
        self.assertNotIn(("CL", "carried"), mine)  # casual leave is not carried forward
        self.assertEqual(mine[("EL", "carried")], 45)  # 50 left, at most 45 carried
        self.assertEqual(mine[("EL", "yearly")], 15)
        self.assertNotIn(("EL", "yearly"), ravi)  # earned leave: permanent staff only
        self.assertNotIn(("LWP", "yearly"), mine)  # no limit, no balance
        self.assertNotIn(("MAT", "yearly"), mine)  # at most 182 days for one leave, not a yearly balance
        self.assertTrue(AuditEvent.objects.filter(action="leave_year_started").exists())

    def test_waiting_leave_of_the_old_year_must_be_decided_first(self):
        self.add(self.meena, self.cl, D(2026, 12, 1))
        self.client.force_login(self.w.head_a)
        with _today(D(2027, 1, 2)):
            self.assertContains(self.client.get(reverse("staff:leave_year")), "Approve or refuse it first.")
            self.assertContains(self.client.post(reverse("staff:leave_year"), {"step": "next_save"}),
                                "First approve or refuse the leave of the old year")
            self.client.force_login(self.w.hr_a)
            self.assertContains(self.add(self.meena, self.cl, D(2027, 1, 4), step="check"),
                                "The new leave year has not been started yet.")
        with tenant_scope(self.w.a):
            self.assertEqual(LeaveYear.objects.count(), 1)


class EntryRulesTests(TestCase):
    def test_balance_entries_are_never_changed_or_deleted(self):
        w = World()
        with tenant_scope(w.a):
            staff = StaffMember.objects.create(staff_number="S-1", full_name="Meena Fakename", joining_date=D(2020, 1, 1))
            year = LeaveYear.objects.create(start_date=D(2026, 1, 1), end_date=D(2026, 12, 31), is_current=True)
            entry = LeaveEntry.objects.create(staff=staff, leave_type=LeaveType.objects.create(code="CL", name="Casual leave",
                                                                                                days_per_year=12),
                                              leave_year=year, kind=LeaveEntry.Kind.OPENING, days=5)
            entry.days = 6
            with self.assertRaises(PermissionError):
                entry.save()
            with self.assertRaises(PermissionError):
                entry.delete()
