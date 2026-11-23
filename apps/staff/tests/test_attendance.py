import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.staff import attendance
from apps.staff.models import (AttendanceChange, AttendanceStatus, Holiday, StaffAttendance, StaffMember, StaffStatus)

D = datetime.date
TODAY = D(2026, 11, 10)  # FAKE "today": a Tuesday


class AttendanceBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.hr = make_user("hr.only@example.test")
        grant(cls.hr, Role.HR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            make = lambda n, name, **kw: StaffMember.objects.create(staff_number=n, full_name=name, joining_date=D(2020, 1, 1), **kw)
            cls.meena, cls.ravi, cls.sita = make("S-1", "Meena Fakename"), make("S-2", "Ravi Fakename"), make("S-3", "Sita Fakename")
            cls.gone = make("S-4", "Gone Fakename", status=StaffStatus.LEFT, left_on=D(2026, 11, 5))
            cls.new = StaffMember.objects.create(staff_number="S-5", full_name="New Fakename", joining_date=D(2026, 11, 20))

    def setUp(self):
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.hr)

    def post(self, day, **data):
        return self.client.post(reverse("staff:attendance"), {"day": day.strftime("%d-%m-%Y"), **data})

    def marks(self, day):
        with tenant_scope(self.w.a):
            return {a.staff.full_name: a.status for a in StaffAttendance.objects.filter(day=day).select_related("staff")}


class DailyTests(AttendanceBase):
    def test_only_staff_on_the_roll_are_listed(self):
        page = self.client.get(reverse("staff:attendance"))
        names = [line["staff"].full_name for line in page.context["sheet"]["lines"]]
        self.assertEqual(names, ["Meena Fakename", "Ravi Fakename", "Sita Fakename"])  # Gone left on 05-11, New joins on 20-11
        self.assertEqual(page.context["sheet"]["not_marked"], 3)

    def test_mark_everyone_present_asks_first_and_skips_those_already_marked(self):
        check = self.post(TODAY, step="everyone_check")
        self.assertContains(check, "Mark 3 staff present for 10-11-2026?")
        self.assertEqual(self.marks(TODAY), {})
        with tenant_scope(self.w.a):
            StaffAttendance.objects.create(staff=self.ravi, day=TODAY, status=AttendanceStatus.ON_LEAVE)
        self.post(TODAY, step="everyone_save")
        self.assertEqual(self.marks(TODAY), {"Meena Fakename": "present", "Ravi Fakename": "on_leave", "Sita Fakename": "present"})
        self.assertTrue(AuditEvent.objects.filter(action="staff_marked_present").exists())

    def test_only_the_exceptions_change_after_a_check_page(self):
        self.post(TODAY, step="everyone_save")
        data = {f"status_{self.meena.pk}": "present", f"status_{self.ravi.pk}": "absent", f"note_{self.ravi.pk}": "Unwell",
                f"status_{self.sita.pk}": "half_day"}
        check = self.post(TODAY, step="check", **data)
        self.assertEqual(len(check.context["changes"]), 2)
        self.assertContains(check, "Present → <strong>Absent</strong> (Unwell)")
        self.assertEqual(self.marks(TODAY)["Ravi Fakename"], "present")  # nothing saved yet
        self.post(TODAY, step="save", **data)
        self.assertEqual(self.marks(TODAY), {"Meena Fakename": "present", "Ravi Fakename": "absent", "Sita Fakename": "half_day"})

    def test_on_leave_cannot_be_set_by_hand(self):
        self.post(TODAY, step="save", **{f"status_{self.meena.pk}": "on_leave"})
        self.assertEqual(self.marks(TODAY), {})

    def test_changing_an_earlier_day_needs_a_reason_and_is_kept(self):
        day = D(2026, 11, 9)
        self.post(day, step="everyone_save")
        data = {f"status_{self.meena.pk}": "absent"}
        page = self.post(day, step="save", **data)
        self.assertContains(page, "Why are these marks changed?")
        self.assertEqual(self.marks(day)["Meena Fakename"], "present")
        self.post(day, step="save", reason="Was on duty elsewhere, wrongly marked", **data)
        self.assertEqual(self.marks(day)["Meena Fakename"], "absent")
        with tenant_scope(self.w.a):
            change = AttendanceChange.objects.get()
            self.assertEqual((change.from_status, change.to_status), ("present", "absent"))

    def test_days_too_old_or_in_the_future_cannot_be_changed(self):
        self.post(D(2026, 9, 30), step="everyone_save")
        self.post(D(2026, 11, 11), step="everyone_save")
        self.assertEqual(self.marks(D(2026, 9, 30)), {})
        self.assertEqual(self.marks(D(2026, 11, 11)), {})
        self.post(D(2026, 10, 1), step="everyone_save")  # last month is still allowed
        self.assertEqual(len(self.marks(D(2026, 10, 1))), 4)  # Gone Fakename had not left yet on 01-10

    def test_holiday_needs_no_attendance_but_staff_on_duty_can_be_marked(self):
        with tenant_scope(self.w.a):
            Holiday.objects.create(day=D(2026, 11, 9), name="Fake festival")
        page = self.client.get(reverse("staff:attendance"), {"day": "09-11-2026"})
        self.assertContains(page, "Holiday: Fake festival. No attendance is needed.")
        self.assertNotContains(page, "Mark everyone present")
        on_duty = self.client.get(reverse("staff:attendance"), {"day": "09-11-2026", "on_duty": "1"})
        self.assertContains(on_duty, "Mark everyone present")

    def test_accountant_cannot_mark_attendance(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get(reverse("staff:attendance")).status_code, 403)


class MonthSheetTests(AttendanceBase):
    def test_letters_and_totals_follow_the_daily_marks_and_the_calendar(self):
        with tenant_scope(self.w.a):
            Holiday.objects.create(day=D(2026, 11, 9), name="Fake festival")
            for day, status in ((D(2026, 11, 2), "present"), (D(2026, 11, 3), "half_day"), (D(2026, 11, 4), "late"),
                                (D(2026, 11, 5), "absent")):
                StaffAttendance.objects.create(staff=self.meena, day=day, status=status)
            sheet = attendance.month_sheet(2026, 11, today=TODAY)
        row = {r["staff"].full_name: r for r in sheet["rows"]}["Meena Fakename"]
        cells = row["cells"]
        self.assertEqual(cells[0:10], ["–", "P", "½", "LT", "A", "?", "?", "–", "H", "?"])  # 1st is a Sunday
        self.assertEqual(cells[10], "")  # 11th: still to come
        t = row["totals"]
        self.assertEqual((t["present"], t["absent"], t["half"], t["late"], t["not_marked"]), (Decimal("2.5"), 1, 1, 1, 3))  # 6th, 7th and 10th not marked
        gone = {r["staff"].full_name: r for r in sheet["rows"]}["Gone Fakename"]
        self.assertEqual(gone["cells"][4:6], ["?", ""])  # 5th (last day) not marked; nothing after leaving
        page = self.client.get(reverse("staff:attendance_month"), {"month": "2026-11"})
        self.assertContains(page, "Monthly attendance sheet")
        self.assertContains(page, "P = present")

    def test_hr_home_shows_todays_attendance(self):
        self.post(TODAY, step="everyone_save")
        tiles = {t["label"]: t["value"] for t in self.client.get(reverse("home")).context["glance"]}
        self.assertEqual(tiles["Present today"], 3)
        self.assertEqual(tiles["Attendance today: not marked yet"], 0)
