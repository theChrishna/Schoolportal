import datetime
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.roles import Role
from apps.core.templatetags.display import inr
from apps.core.tenancy import tenant_scope
from apps.students.models import Guardian, Student, StudentGuardian

from .helpers import World, grant, make_user
from apps.core.tests.helpers import make_student


class FormatTests(TestCase):
    def test_money_uses_rupee_sign_and_indian_grouping(self):
        self.assertEqual(inr(Decimal("1234567.5")), "₹12,34,567.50")
        self.assertEqual(inr(500), "₹500.00")
        self.assertEqual(inr(Decimal("100000")), "₹1,00,000.00")
        self.assertEqual(inr(None), "—")


class EaseOfUseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            cls.student = make_student(admission_number="A-1", full_name="Fake Student", class_name="BA",
                                                 date_of_birth=datetime.date(2007, 8, 5))
            cls.guardian = Guardian.objects.create(full_name="Fake Parent", phone="9000000001")
            cls.link = StudentGuardian.objects.create(student=cls.student, guardian=cls.guardian, relation="father")

    def setUp(self):
        self.client.force_login(self.registrar)

    def test_dates_are_shown_and_typed_as_dd_mm_yyyy(self):
        page = self.client.get(reverse("students:detail", args=[self.student.pk]))
        self.assertContains(page, "05-08-2007")
        self.client.post(reverse("students:edit", args=[self.student.pk]), {
            "admission_number": "A-1", "full_name": "Fake Student", "date_of_birth": "15/08/2006", "class_name": "BA",
        })
        with tenant_scope(self.w.a):
            self.student.refresh_from_db()
        self.assertEqual(self.student.date_of_birth, datetime.date(2006, 8, 15))
        bad = self.client.post(reverse("students:edit", args=[self.student.pk]), {
            "admission_number": "A-1", "full_name": "Fake Student", "date_of_birth": "2006-15-08", "class_name": "BA",
        })
        self.assertContains(bad, "Write the date as DD-MM-YYYY")

    def test_required_boxes_say_so_in_words_and_errors_are_plain(self):
        response = self.client.post(reverse("students:create"), {})
        self.assertContains(response, "(required)")
        self.assertContains(response, "Please fill this in.")
        self.assertNotContains(response, "This field is required")

    def test_removing_a_guardian_asks_first_in_plain_words(self):
        url = reverse("students:guardian_unlink", args=[self.student.pk, self.link.pk])
        page = self.client.get(url)
        self.assertContains(page, "Remove Fake Parent from Fake Student?")
        self.assertContains(page, "Yes, remove")
        self.assertContains(page, "No, go back")
        with tenant_scope(self.w.a):
            self.assertTrue(StudentGuardian.objects.filter(pk=self.link.pk).exists())  # nothing happened yet
        self.client.post(url)
        with tenant_scope(self.w.a):
            self.assertFalse(StudentGuardian.objects.filter(pk=self.link.pk).exists())

    def test_home_page_shows_tasks_for_the_role(self):
        home = self.client.get(reverse("home"))
        self.assertContains(home, "Find a student")
        self.assertContains(home, "Add a student")
        self.assertNotContains(home, "Documents we collect")  # head and chairman only
        self.client.force_login(self.w.hr_a)
        self.assertNotContains(self.client.get(reverse("home")), "Find a student")

    def test_header_shows_where_you_are_working(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        page = self.client.get(reverse("home"))
        self.assertContains(page, "You are working in:")
        self.assertContains(page, "Change institute")

    @override_settings(DEBUG=False)
    def test_friendly_page_when_something_is_not_found(self):
        response = self.client.get(reverse("students:detail", args=[999999]))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We couldn't find that page", status_code=404)
