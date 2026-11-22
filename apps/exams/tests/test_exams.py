import datetime

from django.test import TestCase
from django.urls import reverse

from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user, make_student, school_class, school_year
from apps.exams.models import Exam
from apps.students.models import Student


class ExamPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            make_student(admission_number="A-1", full_name="Fake One", class_name="BA Year 1")
            cls.year, cls.ba1 = school_year(), school_class("BA Year 1")[0]

    def test_registrar_adds_an_exam_with_classes_and_dates(self):
        self.client.force_login(self.registrar)
        response = self.client.post(reverse("exams:create"), {
            "name": "Fake BA Part I Exam", "academic_year": self.year.pk, "start_date": "10-03-2027",
            "classes": [self.ba1.pk],
        })
        with tenant_scope(self.w.a):
            exam = Exam.objects.get()
            self.assertEqual((exam.start_date, exam.class_names), (datetime.date(2027, 3, 10), ["BA Year 1"]))
        self.assertRedirects(response, exam.get_absolute_url())

    def test_accountant_cannot_see_exams(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(self.client.get(reverse("exams:list")).status_code, 403)
