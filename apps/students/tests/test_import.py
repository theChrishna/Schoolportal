import datetime
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user, make_student
from apps.students.models import Guardian, Student, StudentImport
from apps.students import importer

HEADER = "admission_number,full_name,class,date_of_birth,guardian1_name,guardian1_relation,guardian1_phone\n"


def csv_file(body, name="students.csv"):
    return SimpleUploadedFile(name, (HEADER + body).encode("utf-8"), content_type="text/csv")


class ImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            make_student(admission_number="OLD-1", full_name="Existing Fake", class_name="BA Year 1")

    def setUp(self):
        self.client.force_login(self.w.head_a)  # imports are a Data tool: chairman and head only

    def upload(self, body, name="students.csv"):
        response = self.client.post(reverse("students:import"), {"file": csv_file(body, name)})
        with tenant_scope(self.w.a):
            return response, StudentImport.objects.order_by("-id").first()

    def test_valid_file_previews_then_imports(self):
        body = (
            "N-1,Fake One,BA Year 1,01-02-2007,Ravi Fakename,father,9000000001\n"
            "N-2,Fake Two,BA Year 1,02/03/2007,Ravi Fakename,father,9000000001\n"  # sibling: same guardian
        )
        response, batch = self.upload(body)
        self.assertRedirects(response, reverse("students:import_preview", args=[batch.pk]))
        self.assertEqual((batch.row_count, batch.error_count), (2, 0))
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.count(), 1)  # nothing saved yet

        self.client.post(reverse("students:import_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.count(), 3)
            self.assertEqual(Guardian.objects.count(), 1)
            batch.refresh_from_db()
            self.assertEqual((batch.state, batch.rows, batch.imported_count), ("imported", [], 2))
        with tenant_scope(self.w.b):
            self.assertEqual(Student.objects.count(), 0)  # only the active institute
        self.assertTrue(AuditEvent.objects.filter(action="students_imported").exists())

    def test_errors_block_the_import(self):
        body = (
            "N-1,,BA Year 1,01-02-2007,,,\n"                         # missing name
            "N-2,Fake,BA Year 1,31-02-2007,,,\n"                     # impossible date
            "N-2,Fake Again,BA Year 1,,,,\n"                          # repeated number
            "OLD-1,Fake,BA Year 1,,,,\n"                              # already exists
            "N-3,Fake,BA Year 1,,Guardian Fake,father,123\n"          # short phone
        )
        _, batch = self.upload(body)
        self.assertEqual(batch.error_count, 5)
        self.client.post(reverse("students:import_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.count(), 1)

    def test_missing_required_column_is_reported(self):
        bad = SimpleUploadedFile("x.csv", b"full_name,class\nFake,BA\n", content_type="text/csv")
        response = self.client.post(reverse("students:import"), {"file": bad})
        self.assertContains(response, "These columns are missing: admission_number.")

    def test_xlsx_with_excel_dates(self):
        from openpyxl import Workbook

        wb = Workbook()
        wb.active.append(["admission_number", "full_name", "class", "date_of_birth", "guardian1_phone"])
        wb.active.append(["X-1", "Excel Fake", "BSc Year 1", datetime.datetime(2007, 4, 5), 9000000002])
        buf = io.BytesIO()
        wb.save(buf)
        upload = SimpleUploadedFile("s.xlsx", buf.getvalue())
        self.client.post(reverse("students:import"), {"file": upload})
        with tenant_scope(self.w.a):
            batch = StudentImport.objects.get()
        row = batch.rows[0]
        self.assertEqual(row["clean"]["date_of_birth"], "2007-04-05")
        self.assertIn("guardian1_name is empty, but other guardian1 columns are filled", row["errors"])

    def test_expired_preview_cannot_be_imported_and_is_cleared(self):
        _, batch = self.upload("N-1,Fake,BA Year 1,,,,\n")
        with tenant_scope(self.w.a):
            StudentImport.objects.filter(pk=batch.pk).update(created_at=timezone.now() - datetime.timedelta(hours=25))
        self.client.post(reverse("students:import_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.count(), 1)
        self.assertEqual(importer.clear_expired_imports(), 0)  # already cleared by the confirm attempt

        _, batch2 = self.upload("N-2,Fake,BA Year 1,,,,\n")
        with tenant_scope(self.w.a):
            StudentImport.objects.filter(pk=batch2.pk).update(created_at=timezone.now() - datetime.timedelta(hours=25))
        self.assertEqual(importer.clear_expired_imports(), 1)
        with tenant_scope(self.w.a):
            batch2.refresh_from_db()
            self.assertEqual((batch2.state, batch2.rows), ("expired", []))

    def test_checked_file_neutralises_formulas(self):
        _, batch = self.upload('N-1,"=HYPERLINK(""http://evil.test"",""x"")",BA Year 1,,,,\n')
        response = self.client.get(reverse("students:import_report", args=[batch.pk]))
        ws = load_workbook(io.BytesIO(response.content)).active
        name_cell = ws.cell(row=2, column=2)
        self.assertEqual(name_cell.data_type, "s")
        self.assertTrue(name_cell.value.startswith("'="))


class ImportPermissionTests(TestCase):
    def test_registrar_cannot_use_the_import(self):
        w = World()
        registrar = make_user("registrar.b@example.test")
        grant(registrar, Role.REGISTRAR, institute=w.a)
        self.client.force_login(registrar)
        self.assertEqual(self.client.get(reverse("students:import")).status_code, 403)
