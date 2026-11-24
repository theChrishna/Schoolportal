from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.core.roles import ROLE_PERMISSIONS, Perm, Role
from apps.core.tenancy import tenant_scope
from apps.documents import services as document_services
from apps.documents.fake import fake_pdf
from apps.documents.models import DocumentType
from apps.students.models import Student

from .helpers import World, grant, make_user
from apps.core.tests.helpers import make_student, school_class


class DataToolsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)

    def test_tools_are_for_chairman_and_head_only(self):
        for perm in (Perm.STUDENTS_IMPORT, Perm.DOCUMENTS_BULK_UPLOAD, Perm.SCHOLARSHIPS_IMPORT):
            holders = {role for role, perms in ROLE_PERMISSIONS.items() if perm in perms}
            self.assertEqual(holders, {Role.CHAIRMAN, Role.INSTITUTE_HEAD}, perm)

    def test_head_sees_the_tools_in_one_place(self):
        self.client.force_login(self.w.head_a)
        self.assertContains(self.client.get(reverse("home")), "<strong>Setup</strong>")
        page = self.client.get(reverse("core:data_tools"))
        for label in ("Add many students from a file", "Add many scanned documents at once",
                      "Add the scholarship list from a file", "Documents we collect"):
            self.assertContains(page, label)

    def test_registrar_has_no_data_tools(self):
        self.client.force_login(self.registrar)
        self.assertNotContains(self.client.get(reverse("home")), "<strong>Setup</strong>")
        self.assertEqual(self.client.get(reverse("core:data_tools")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("students:list")), "Add many students from a file")


class SaveAndAddNextTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            document_services.add_standard_types()
            cls.student = make_student(admission_number="A-1", full_name="Fake Student", class_name="BA")
            cls.choice = f"s:{school_class('BA Year 1', 'B')[1].pk}"

    def setUp(self):
        self.client.force_login(self.registrar)

    def test_next_student_keeps_class_and_section(self):
        response = self.client.post(reverse("students:create"), {
            "admission_number": "A-2", "full_name": "Second Fake", "date_of_birth": "01-01-2007",
            "class_choice": self.choice, "status": "active", "then": "next",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("/students/new/?", response["Location"])
        form = self.client.get(response["Location"]).context["form"]
        self.assertEqual(form.initial["class_choice"], self.choice)

    def test_another_guardian(self):
        response = self.client.post(reverse("students:guardian_add", args=[self.student.pk]), {
            "full_name": "Fake Father", "relation": "father", "phone": "9000000011", "then": "next",
        })
        self.assertRedirects(response, reverse("students:guardian_add", args=[self.student.pk]))

    def test_next_missing_document_is_chosen(self):
        with tenant_scope(self.w.a):
            photo = DocumentType.objects.get(code="PHOTO")
            birth = DocumentType.objects.get(code="BIRTH")
        response = self.client.post(reverse("documents:upload", args=[self.student.pk]), {
            "document_type": photo.pk, "file": SimpleUploadedFile("p.pdf", fake_pdf()), "then": "next",
        })
        self.assertEqual(response["Location"], f"{reverse('documents:upload', args=[self.student.pk])}?type={birth.pk}")


class PrintableListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            document_services.add_standard_types()
            for i in range(60):  # more than one screen page (50)
                make_student(admission_number=f"A-{i:03d}", full_name=f"Fake {i:03d}", class_name="BA")

    def setUp(self):
        self.client.force_login(self.registrar)

    def test_print_view_shows_every_student_on_one_page(self):
        screen = self.client.get(reverse("students:list"))
        self.assertEqual(len(screen.context["rows"]), 50)
        self.assertContains(screen, "Print this list")
        printed = self.client.get(reverse("students:list"), {"print": "1"})
        self.assertEqual(len(printed.context["rows"]), 60)
        self.assertContains(printed, "Print this page")

    def test_student_summary_and_missing_documents_report(self):
        with tenant_scope(self.w.a):
            student = Student.objects.get(admission_number="A-000")
        summary = self.client.get(reverse("students:print", args=[student.pk]))
        self.assertContains(summary, "Must-have documents")
        self.assertContains(summary, "Missing")
        report = self.client.get(reverse("documents:missing"))
        self.assertContains(report, "60 of 60 students still miss documents.")
        self.assertContains(report, "Birth certificate")
