import datetime

from django.test import TestCase
from django.urls import reverse

from apps.academics.models import AcademicYear, Enrolment, SchoolClass, Section
from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_student, make_user, school_class, school_year
from apps.exams.models import Exam
from apps.students.models import Student
from apps.students.status import StudentStatus


class AcademicsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            cls.year = school_year("2026-27")
            cls.next_year = school_year("2027-28", current=False)

    def setUp(self):
        self.client.force_login(self.w.head_a)


class YearTests(AcademicsBase):
    def test_a_year_without_dates_cannot_become_current(self):
        with tenant_scope(self.w.a):
            empty = AcademicYear.objects.create(name="2028-29")
        self.client.post(reverse("academics:year_current", args=[empty.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(AcademicYear.objects.get(is_current=True), self.year)

    def test_head_adds_a_year_with_dd_mm_yyyy_dates_and_makes_it_current(self):
        response = self.client.post(reverse("academics:year_create"),
                                    {"name": "2028-29", "start_date": "01-04-2028", "end_date": "31-03-2029"})
        self.assertRedirects(response, reverse("academics:years"))
        with tenant_scope(self.w.a):
            new = AcademicYear.objects.get(name="2028-29")
        self.assertEqual(new.start_date, datetime.date(2028, 4, 1))
        self.client.post(reverse("academics:year_current", args=[new.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(list(AcademicYear.objects.filter(is_current=True)), [new])

    def test_badly_written_year_name_is_refused(self):
        response = self.client.post(reverse("academics:year_create"),
                                    {"name": "2028", "start_date": "01-04-2028", "end_date": "31-03-2029"})
        self.assertContains(response, "Write the year like this: 2026-27")

    def test_registrar_cannot_set_up_years_or_move_students(self):
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.get(reverse("academics:years")).status_code, 403)
        self.assertEqual(self.client.get(reverse("academics:promote")).status_code, 403)


class ConversionTests(AcademicsBase):
    def setUp(self):
        super().setUp()
        with tenant_scope(self.w.a):
            Student.objects.create(admission_number="A-1", full_name="Fake One", old_class_text="BA Year 1", old_section_text="A")
            Student.objects.create(admission_number="A-2", full_name="Fake Two", old_class_text="B.A. Year 1", old_section_text="B")
            Student.objects.create(admission_number="A-3", full_name="Fake Three", old_class_text="BA Year 2")
            self.exam = Exam.objects.create(name="Fake exam", academic_year=self.year, start_date=datetime.date(2027, 3, 1),
                                            old_class_names=["B.A. Year 1"])
        self.url = reverse("academics:convert")
        self.names = {"name_0": "BA Year 1", "name_1": "BA Year 1", "name_2": "BA Year 2"}  # sorted old names

    def test_check_page_shows_joined_names_and_saves_nothing(self):
        page = self.client.get(self.url)
        self.assertEqual([r["text"] for r in page.context["rows"]], ["B.A. Year 1", "BA Year 1", "BA Year 2"])
        check = self.client.post(self.url, {**self.names, "step": "check"})
        self.assertContains(check, "Names joined")
        self.assertContains(check, "3 students will be put in these classes for 2026-27")
        with tenant_scope(self.w.a):
            self.assertFalse(SchoolClass.objects.exists())

    def test_save_creates_classes_sections_and_enrolments_and_links_exams(self):
        self.client.post(self.url, {**self.names, "step": "save"})
        with tenant_scope(self.w.a):
            self.assertEqual(sorted(SchoolClass.objects.values_list("name", flat=True)), ["BA Year 1", "BA Year 2"])
            self.assertEqual(sorted(Section.objects.values_list("name", flat=True)), ["A", "B"])
            two = Student.objects.get(admission_number="A-2")
            self.assertEqual(two.class_section, "BA Year 1 – B")
            self.assertEqual(two.current_enrolment.how, Enrolment.How.CONVERTED)
            self.assertEqual(self.exam.class_names, ["BA Year 1"])
        self.assertTrue(AuditEvent.objects.filter(action="classes_converted").exists())
        self.assertContains(self.client.get(self.url), "Every student already has a class")

    def test_an_empty_name_is_an_error(self):
        response = self.client.post(self.url, {**self.names, "name_2": " ", "step": "save"})
        self.assertContains(response, "Write the class name for “BA Year 2”")
        with tenant_scope(self.w.a):
            self.assertFalse(Enrolment.objects.exists())


class PromotionTests(AcademicsBase):
    def setUp(self):
        super().setUp()
        with tenant_scope(self.w.a):
            self.y1, _s = school_class("BA Year 1", "A")
            self.y2, _s = school_class("BA Year 2", "A")
            self.y1.next_class = self.y2
            self.y1.save()
            self.y2.is_last = True
            self.y2.save()
            self.up = make_student(admission_number="A-1", full_name="Fake Up", class_name="BA Year 1", section="A")
            self.repeat = make_student(admission_number="A-2", full_name="Fake Repeat", class_name="BA Year 1", section="A")
            self.left = make_student(admission_number="A-3", full_name="Fake Left", class_name="BA Year 1")
            self.final = make_student(admission_number="A-4", full_name="Fake Final", class_name="BA Year 2")
        self.url = reverse("academics:promote")

    def post(self, school_class, step, **choices):
        data = {"to_year": self.next_year.pk, "school_class": school_class.pk, "step": step}
        for student, choice in choices.items():
            data[f"choice_{getattr(self, student).pk}"] = choice
        return self.client.post(self.url, data)

    def test_check_shows_counts_and_exceptions_and_saves_nothing(self):
        page = self.post(self.y1, "check", repeat="repeat", left="left")
        self.assertContains(page, "1 student moves up to BA Year 2")
        self.assertContains(page, "1 student repeats this class")
        self.assertContains(page, 'Fake Left (<span class="id-number">A-3</span>)')
        with tenant_scope(self.w.a):
            self.assertFalse(Enrolment.objects.filter(year=self.next_year).exists())

    def test_save_moves_up_keeps_section_repeats_and_marks_left(self):
        self.post(self.y1, "save", repeat="repeat", left="left")
        with tenant_scope(self.w.a):
            up = Enrolment.objects.get(student=self.up, year=self.next_year)
            self.assertEqual((up.school_class, up.section.name, up.how), (self.y2, "A", Enrolment.How.MOVED_UP))
            again = Enrolment.objects.get(student=self.repeat, year=self.next_year)
            self.assertEqual((again.school_class, again.how), (self.y1, Enrolment.How.REPEATING))
            left = Student.objects.get(pk=self.left.pk)
            self.assertEqual(left.status, StudentStatus.LEFT)
            self.assertEqual(left.status_changes.get().effective_date, self.year.end_date)
            # The year-1 class records stay as they were.
            self.assertEqual(Enrolment.objects.filter(year=self.year, ended_at__isnull=True).count(), 4)
        # Done students no longer show up for this class.
        page = self.client.get(self.url, {"to_year": self.next_year.pk, "school_class": self.y1.pk})
        self.assertEqual(page.context["students"], [])

    def test_last_class_completes_the_course_by_default(self):
        self.post(self.y2, "save")
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.get(pk=self.final.pk).status, StudentStatus.ALUMNI)

    def test_moving_up_without_a_next_class_is_refused(self):
        with tenant_scope(self.w.a):
            self.y1.next_class = None
            self.y1.save()
        page = self.post(self.y1, "save")
        self.assertContains(page, "has no class to move up to")
        with tenant_scope(self.w.a):
            self.assertFalse(Enrolment.objects.filter(year=self.next_year).exists())


class ChangeClassTests(AcademicsBase):
    def test_registrar_changes_section_with_a_reason_and_history_keeps_both(self):
        with tenant_scope(self.w.a):
            student = make_student(admission_number="A-1", full_name="Fake One", class_name="BA Year 1", section="A")
            b = school_class("BA Year 1", "B")[1]
        self.client.force_login(self.registrar)
        url = reverse("students:class", args=[student.pk])
        self.assertContains(self.client.post(url, {"class_choice": f"s:{b.pk}", "reason": ""}), "Please fill this in.")
        self.client.post(url, {"class_choice": f"s:{b.pk}", "reason": "Moved to section B"})
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.get(pk=student.pk).class_section, "BA Year 1 – B")
            self.assertEqual(student.enrolments.count(), 2)
        profile = self.client.get(reverse("students:detail", args=[student.pk]))
        self.assertContains(profile, "Moved to section B")
        self.assertContains(profile, "replaced")
        self.assertTrue(AuditEvent.objects.filter(action="student_class_changed").exists())
