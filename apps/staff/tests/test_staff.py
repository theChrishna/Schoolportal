import datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.staff import calendar
from apps.staff.models import Department, Holiday, StaffChange, StaffMember, StaffStatus, WorkingWeek

D = datetime.date


class StaffBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.hr = make_user("hr.only@example.test")
        grant(cls.hr, Role.HR, institute=cls.w.a)
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        cls.cashier = make_user("cashier.a@example.test")
        grant(cls.cashier, Role.CASHIER, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            cls.office = Department.objects.create(name="Office")
            cls.meena = StaffMember.objects.create(staff_number="S-1", full_name="Meena Fakename", department=cls.office,
                                                   joining_date=D(2020, 6, 1))
        with tenant_scope(cls.w.b):
            cls.other = StaffMember.objects.create(staff_number="S-1", full_name="Meena Fakename", joining_date=D(2021, 1, 1))

    def setUp(self):
        self.client.force_login(self.hr)

    def add(self, **data):
        post = {"staff_number": "S-2", "full_name": "Ravi Fakename", "job_kind": "contract", "joining_date": "01-07-2026",
                "department": self.office.pk, **data}
        return self.client.post(reverse("staff:create"), post)


class AccessTests(StaffBase):
    def test_only_hr_head_and_chairman_see_staff(self):
        self.assertContains(self.client.get(reverse("staff:list")), "Meena Fakename")
        for user in (self.w.accountant_both, self.registrar, self.cashier):
            self.client.force_login(user)
            if user == self.w.accountant_both:
                self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
            self.assertEqual(self.client.get(reverse("staff:list")).status_code, 403, user)

    def test_a_person_at_two_institutes_has_two_separate_records(self):
        with tenant_scope(self.w.a):
            self.assertEqual(list(StaffMember.objects.values_list("pk", flat=True)), [self.meena.pk])
        with tenant_scope(self.w.b):
            self.assertEqual(list(StaffMember.objects.values_list("pk", flat=True)), [self.other.pk])
        self.assertEqual(self.client.get(reverse("staff:detail", args=[self.other.pk])).status_code, 404)


class RecordTests(StaffBase):
    def test_add_staff_writes_history_and_staff_number_is_unique_here(self):
        self.add()
        with tenant_scope(self.w.a):
            ravi = StaffMember.objects.get(staff_number="S-2")
            self.assertEqual(ravi.changes.get().kind, StaffChange.Kind.JOINED)
        self.assertContains(self.add(full_name="Another"), "already has this staff number")
        self.assertTrue(AuditEvent.objects.filter(action="staff_added").exists())

    def test_login_link_must_be_a_portal_user_of_this_institute(self):
        outsider = make_user("someone.else@example.test")
        self.assertContains(self.add(login_email="someone.else@example.test"), "No portal user with this email works at this institute")
        self.add(login_email=self.registrar.email)
        with tenant_scope(self.w.a):
            self.assertEqual(StaffMember.objects.get(staff_number="S-2").user, self.registrar)
        self.assertContains(self.add(staff_number="S-3", login_email=self.registrar.email), "already linked")
        self.assertIsNotNone(outsider)

    def test_change_job_and_leaving_are_kept_in_the_history(self):
        with tenant_scope(self.w.a):
            library = Department.objects.create(name="Library")
        url = reverse("staff:job", args=[self.meena.pk])
        data = {"department": library.pk, "designation": "", "job_kind": "permanent", "effective_date": "01-08-2026",
                "reason": "Moved to the library"}
        self.client.post(url, {**data, "step": "save"})
        self.client.post(reverse("staff:left", args=[self.meena.pk]), {"day": "30-09-2026", "reason": "Resigned", "step": "save"})
        with tenant_scope(self.w.a):
            meena = StaffMember.objects.get(pk=self.meena.pk)
            self.assertEqual((meena.department, meena.status), (library, StaffStatus.LEFT))
            kinds = list(meena.changes.order_by("changed_at").values_list("kind", flat=True))
            self.assertEqual(kinds, [StaffChange.Kind.JOB, StaffChange.Kind.LEFT])
            change = meena.changes.get(kind=StaffChange.Kind.JOB)
            with self.assertRaises(PermissionError):
                change.save()
        page = self.client.get(reverse("staff:detail", args=[self.meena.pk]), {"tab": "history"})
        self.assertContains(page, "Moved to the library")


class CalendarTests(StaffBase):
    def test_default_week_holidays_and_a_new_rule_from_a_date(self):
        with tenant_scope(self.w.a):
            self.assertEqual(calendar.day_kind(D(2026, 11, 22))[0], calendar.OFF)  # Sunday
            self.assertEqual(calendar.day_kind(D(2026, 11, 14))[0], calendar.WORKING)  # 2nd Saturday, all Saturdays work
            Holiday.objects.create(day=D(2026, 11, 9), name="Fake festival")
            self.assertEqual(calendar.day_kind(D(2026, 11, 9)), (calendar.HOLIDAY, "Fake festival"))
            WorkingWeek.objects.create(effective_from=D(2026, 12, 1), weekdays=[0, 1, 2, 3, 4], saturdays="2_4_off")
            self.assertEqual(calendar.day_kind(D(2026, 11, 14))[0], calendar.WORKING)  # before the new rule
            self.assertEqual(calendar.day_kind(D(2026, 12, 12))[0], calendar.OFF)  # 2nd Saturday of December
            self.assertEqual(calendar.day_kind(D(2026, 12, 5))[0], calendar.WORKING)  # 1st Saturday

    def test_hr_manages_holidays_but_not_the_working_days(self):
        self.client.post(reverse("staff:holidays"), {"day": "26-01-2027", "name": "Republic Day"})
        with tenant_scope(self.w.a):
            self.assertTrue(Holiday.objects.filter(name="Republic Day").exists())
        self.assertEqual(self.client.get(reverse("staff:working_days")).status_code, 403)
        self.client.force_login(self.w.head_a)
        self.client.post(reverse("staff:working_days"), {"weekdays": ["0", "1", "2", "3", "4"], "saturdays": "none",
                                                         "effective_from": "01-01-2027", "step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(WorkingWeek.objects.get().saturdays, "none")


class ImportTests(StaffBase):
    def upload(self, text, user=None):
        self.client.force_login(user or self.w.head_a)
        f = SimpleUploadedFile("staff.csv", ("staff_number,full_name,department,designation,kind_of_job,joining_date,phone\n" + text).encode())
        return self.client.post(reverse("staff:import"), {"file": f}, follow=True)

    def test_only_head_and_chairman_can_import(self):
        self.client.force_login(self.hr)
        self.assertEqual(self.client.get(reverse("staff:import")).status_code, 403)

    def test_problems_are_listed_and_nothing_is_saved(self):
        page = self.upload("S-1,Clash Fakename,Office,,permanent,01-06-2020,\n"
                           "S-9,Bad Kind,Office,,forever,01-06-2020,\n"
                           "S-9,Twice,Office,,contract,99-99-2020,\n")
        self.assertContains(page, "already belongs to a staff member of this institute")
        self.assertContains(page, "kind_of_job &#x27;forever&#x27; must be")
        self.assertContains(page, "used twice in the file")
        self.assertContains(page, "Print this page")
        self.assertNotContains(page, "Save 3 staff")

    def test_a_good_file_saves_all_at_once_and_adds_new_departments(self):
        page = self.upload("S-10,Asha Fakename,Science,Lab Assistant,part-time,15-06-2024,9876543210\n"
                           "S-11,Bina Fakename,Office,Clerk,contract,01-07-2025,\n")
        self.assertContains(page, "department “Science” will be added")
        batch = page.context["batch"]
        self.client.post(reverse("staff:import_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            asha = StaffMember.objects.get(staff_number="S-10")
            self.assertEqual((asha.department.name, asha.job_kind, asha.changes.count()), ("Science", "part_time", 1))
            self.assertEqual(StaffMember.objects.count(), 3)
        self.assertTrue(AuditEvent.objects.filter(action="staff_imported").exists())
