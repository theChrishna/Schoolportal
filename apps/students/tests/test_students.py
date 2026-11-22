import datetime

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.core.tests.helpers import make_student as fake_student
from apps.academics.models import SchoolClass
from apps.students.models import Guardian, Student, StudentStatusChange
from apps.students.status import StudentStatus


def make_student(institute, number="A-001", name="Test Student", **extra):
    with tenant_scope(institute):
        return fake_student(admission_number=number, full_name=name, class_name="BA Year 1", **extra)


class StudentTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        cls.student_a = make_student(cls.w.a, "A-001", "Asha Fakename")
        cls.student_b = make_student(cls.w.b, "B-001", "Bina Fakename")
        with tenant_scope(cls.w.a):
            cls.ba1 = SchoolClass.objects.get(name="BA Year 1")

    def new_student_post(self, **overrides):
        data = {
            "admission_number": "A-100", "full_name": "New Fake Student", "date_of_birth": "2007-05-01",
            "class_choice": f"c:{self.ba1.pk}", "status": "active",
            "guardian_name": "Ramesh Fakename", "guardian_relation": "father", "guardian_phone": "+91 90000 11111",
        }
        data.update(overrides)
        return self.client.post(reverse("students:create"), data)


class TenantAndUniquenessTests(StudentTestBase):
    def test_other_institutes_students_are_invisible(self):
        self.client.force_login(self.w.head_a)
        response = self.client.get(reverse("students:list"))
        self.assertContains(response, "Asha Fakename")
        self.assertNotContains(response, "Bina Fakename")
        self.assertEqual(self.client.get(reverse("students:detail", args=[self.student_b.pk])).status_code, 404)

    def test_admission_number_unique_per_institute(self):
        make_student(self.w.b, "A-001", "Same number, other institute")  # allowed
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_student(self.w.a, "A-001", "Duplicate")

    def test_number_can_be_reused_after_entered_in_error(self):
        with tenant_scope(self.w.a):
            Student.objects.filter(pk=self.student_a.pk).update(status=StudentStatus.ENTERED_IN_ERROR)
        make_student(self.w.a, "A-001", "Correct record")  # no error


class PermissionTests(StudentTestBase):
    def test_hr_cannot_see_students(self):
        self.client.force_login(self.w.hr_a)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 403)

    def test_accountant_can_view_but_not_add(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("students:create")).status_code, 403)
        self.assertEqual(self.new_student_post().status_code, 403)

    def test_registrar_adds_student_with_guardian(self):
        self.client.force_login(self.registrar)
        response = self.new_student_post()
        with tenant_scope(self.w.a):
            student = Student.objects.get(admission_number="A-100")
            self.assertRedirects(response, reverse("students:detail", args=[student.pk]))
            link = student.guardian_links.get()
            self.assertEqual(link.guardian.phone, "9000011111")  # +91 and spaces removed
            self.assertTrue(link.is_primary_contact)
        self.assertTrue(AuditEvent.objects.filter(action="student_created", target_id=str(student.pk)).exists())

    def test_sibling_reuses_existing_guardian(self):
        self.client.force_login(self.registrar)
        self.new_student_post()
        self.new_student_post(admission_number="A-101", full_name="Sibling Fakename",
                              guardian_name="ramesh fakename", guardian_phone="09000011111")
        with tenant_scope(self.w.a):
            self.assertEqual(Guardian.objects.count(), 1)
            self.assertEqual(Guardian.objects.get().students.count(), 2)

    def test_search_by_guardian_phone(self):
        self.client.force_login(self.registrar)
        self.new_student_post()
        response = self.client.get(reverse("students:list"), {"q": "90000 11111"})
        self.assertContains(response, "New Fake Student")
        self.assertNotContains(response, "Asha Fakename")


class StatusTests(StudentTestBase):
    def change(self, student, to_status):
        return self.client.post(reverse("students:status", args=[student.pk]), {
            "to_status": to_status, "effective_date": "2026-11-01", "reason": "Fake reason for test",
        })

    def test_active_to_left_is_recorded(self):
        self.client.force_login(self.registrar)
        self.change(self.student_a, StudentStatus.LEFT)
        with tenant_scope(self.w.a):
            self.student_a.refresh_from_db()
            self.assertEqual(self.student_a.status, StudentStatus.LEFT)
            change = StudentStatusChange.objects.get()
            self.assertEqual((change.from_status, change.to_status), ("active", "left"))
            self.assertEqual(change.effective_date, datetime.date(2026, 11, 1))
        self.assertTrue(AuditEvent.objects.filter(action="student_status_changed").exists())

    def test_disallowed_change_is_rejected(self):
        self.client.force_login(self.registrar)
        self.change(self.student_a, StudentStatus.ALUMNI)
        response = self.change(self.student_a, StudentStatus.ACTIVE)  # alumni -> active not allowed
        self.assertEqual(response.status_code, 200)  # form shown again with an error
        with tenant_scope(self.w.a):
            self.student_a.refresh_from_db()
            self.assertEqual(self.student_a.status, StudentStatus.ALUMNI)

    def test_edit_form_cannot_change_status(self):
        self.client.force_login(self.registrar)
        self.client.post(reverse("students:edit", args=[self.student_a.pk]), {
            "admission_number": "A-001", "full_name": "Asha Fakename", "date_of_birth": "2007-01-01",
            "class_name": "BA Year 2", "status": "alumni",
        })
        with tenant_scope(self.w.a):
            self.student_a.refresh_from_db()
            self.assertEqual(self.student_a.class_name, "BA Year 1")  # class changes on its own page
            self.assertEqual(self.student_a.status, StudentStatus.ACTIVE)

    def test_entered_in_error_hidden_from_default_list(self):
        self.client.force_login(self.registrar)
        self.change(self.student_a, StudentStatus.ENTERED_IN_ERROR)
        self.assertNotContains(self.client.get(reverse("students:list")), "Asha Fakename")
        self.assertNotContains(self.client.get(reverse("students:list"), {"status": "all"}), "Asha Fakename")
