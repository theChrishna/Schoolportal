from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.documents import services
from apps.documents.fake import fake_pdf, fake_png
from apps.documents.models import DocumentType, DocumentVersion, StudentDocument, VersionStatus
from apps.documents.validation import FileRejected, check_file
from apps.students.models import Student

PDF = fake_pdf("test")


class FileCheckTests(TestCase):
    def test_real_pdf_and_png_pass(self):
        self.assertEqual(check_file("scan.PDF", PDF).content_type, "application/pdf")
        self.assertEqual(check_file("photo.png", fake_png()).kind, "png")

    def test_wrong_content_is_rejected(self):
        cases = [
            ("virus.pdf", b"MZ\x90\x00 this is really a program"),   # .exe renamed to .pdf
            ("photo.pdf", fake_png()),                                # PNG content, .pdf name
            ("broken.pdf", b"%PDF-1.4 cut off in the middle"),        # incomplete PDF
            ("empty.png", b""),
        ]
        for name, data in cases:
            with self.subTest(name=name), self.assertRaises(FileRejected):
                check_file(name, data)

    @override_settings(DOCUMENT_MAX_BYTES=1000)
    def test_too_big_is_rejected(self):
        with self.assertRaisesMessage(FileRejected, "but the limit is"):
            check_file("big.pdf", PDF + b" " * 2000)

    @override_settings(DOCUMENT_MAX_IMAGE_SIDE=300)
    def test_image_over_pixel_cap_is_rejected(self):
        with self.assertRaisesMessage(FileRejected, "320 × 200 pixels"):
            check_file("wide.png", fake_png(size=(320, 200)))
        check_file("small.png", fake_png(size=(300, 120)))  # at the cap: fine


class DocumentTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        for inst in (cls.w.a, cls.w.b):
            with tenant_scope(inst):
                services.add_standard_types()
        with tenant_scope(cls.w.a):
            cls.student = Student.objects.create(admission_number="A-1", full_name="Fake Student", class_name="BA")
            cls.types = {t.code: t for t in DocumentType.objects.all()}
        with tenant_scope(cls.w.b):
            cls.student_b = Student.objects.create(admission_number="B-1", full_name="Other Fake", class_name="BA")

    def login(self, user, institute=None):
        self.client.force_login(user)
        if institute:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})

    def upload(self, code, data=PDF, name="scan.pdf", student=None):
        student = student or self.student
        return self.client.post(
            reverse("documents:upload", args=[student.pk]),
            {"document_type": self.types[code].pk, "file": SimpleUploadedFile(name, data)},
        )

    def doc(self, code):
        with tenant_scope(self.w.a):
            return StudentDocument.objects.select_related("current_version").get(
                student=self.student, document_type=self.types[code]
            )


class UploadAndReviewTests(DocumentTestBase):
    def test_upload_stores_file_under_random_name(self):
        self.login(self.registrar)
        self.upload("BIRTH", name="Fake Student birth certificate.pdf")
        version = self.doc("BIRTH").current_version
        self.assertRegex(version.storage_key, rf"^docs/{self.w.a.pk}/[0-9a-f]{{32}}\.pdf$")
        self.assertNotIn("Fake", version.storage_key)
        self.assertEqual(version.original_name, "Fake Student birth certificate.pdf")
        self.assertTrue(storages["documents"].exists(version.storage_key))
        self.assertTrue(AuditEvent.objects.filter(action="document_uploaded").exists())

    def test_fake_pdf_is_refused_by_the_form(self):
        self.login(self.registrar)
        response = self.upload("BIRTH", data=b"MZ not a pdf", name="x.pdf")
        self.assertContains(response, "Only PDF, JPG and PNG files can be added")
        with tenant_scope(self.w.a):
            self.assertFalse(StudentDocument.objects.exists())

    def test_single_type_cannot_be_uploaded_twice(self):
        self.login(self.registrar)
        self.upload("BIRTH")
        response = self.upload("BIRTH")
        self.assertContains(response, "Upload a new copy")

    def test_replace_keeps_old_version(self):
        self.login(self.registrar)
        self.upload("BIRTH")
        document = self.doc("BIRTH")
        self.client.post(reverse("documents:verify", args=[self.student.pk, document.pk]))
        self.client.post(reverse("documents:replace", args=[self.student.pk, document.pk]),
                         {"file": SimpleUploadedFile("new.png", fake_png())})
        with tenant_scope(self.w.a):
            versions = list(DocumentVersion.objects.filter(document=document).order_by("version_number"))
            self.assertEqual([(v.version_number, v.status) for v in versions],
                             [(1, VersionStatus.VERIFIED), (2, VersionStatus.UPLOADED)])
            self.assertEqual(self.doc("BIRTH").current_version, versions[1])

    def test_reject_needs_reason_and_accountant_cannot_verify(self):
        self.login(self.registrar)
        self.upload("BIRTH")
        document = self.doc("BIRTH")
        url = reverse("documents:reject", args=[self.student.pk, document.pk])
        self.assertContains(self.client.post(url, {"reason": ""}), "This field is required")
        self.client.post(url, {"reason": "Unreadable fake scan"})
        version = self.doc("BIRTH").current_version
        self.assertEqual((version.status, version.reviewed_by), (VersionStatus.REJECTED, self.registrar))

        self.upload("FEERCPT")
        self.login(self.w.accountant_both, self.w.a)
        fee_doc = self.doc("FEERCPT")
        response = self.client.post(reverse("documents:verify", args=[self.student.pk, fee_doc.pk]))
        self.assertEqual(response.status_code, 403)

    def test_checklist_counts(self):
        self.login(self.registrar)
        self.upload("PHOTO", data=fake_png(), name="p.png")
        self.upload("BIRTH")
        self.upload("MARKS")
        photo, birth = self.doc("PHOTO"), self.doc("BIRTH")
        self.client.post(reverse("documents:verify", args=[self.student.pk, photo.pk]))
        self.client.post(reverse("documents:reject", args=[self.student.pk, birth.pk]), {"reason": "Wrong file"})
        response = self.client.get(reverse("students:detail", args=[self.student.pk]), {"tab": "documents"})
        checklist = response.context["checklist"]
        self.assertEqual((checklist.required, checklist.submitted, checklist.verified), (6, 2, 1))
        self.assertIn("Birth certificate", [t.name for t in checklist.missing])


class OpenAndLimitTests(DocumentTestBase):
    def setUp(self):
        self.login(self.registrar)
        self.upload("BIRTH")
        self.upload("FEERCPT")
        self.login(self.w.head_a)
        self.upload("INCOME")  # scholarship category: registrar can't upload it

    def test_open_logs_and_redirects_to_short_link(self):
        self.login(self.registrar)
        document = self.doc("BIRTH")
        response = self.client.get(reverse("documents:open", args=[self.student.pk, document.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://storage.test/docs/"))
        self.assertIn("expires=60", response["Location"])
        self.assertEqual(response["Cache-Control"], "no-store")
        event = AuditEvent.objects.get(action="document_opened")
        self.assertEqual((event.actor, event.target_id), (self.registrar, str(document.current_version_id)))

    def test_other_institute_document_is_not_found(self):
        self.login(self.w.head_a)
        document = self.doc("BIRTH")
        self.login(self.w.accountant_both, self.w.b)  # working in institute B now
        response = self.client.get(reverse("documents:open", args=[self.student.pk, document.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(AuditEvent.objects.filter(action="document_opened").exists())

    def test_accountant_sees_only_fee_and_scholarship_documents(self):
        self.login(self.w.accountant_both, self.w.a)
        tab = self.client.get(reverse("students:detail", args=[self.student.pk]), {"tab": "documents"})
        names = [d.document_type.code for d in tab.context["documents"]]
        self.assertEqual(sorted(names), ["FEERCPT", "INCOME"])
        birth = self.doc("BIRTH")
        self.assertEqual(self.client.get(reverse("documents:open", args=[self.student.pk, birth.pk])).status_code, 404)
        form = self.client.get(reverse("documents:upload", args=[self.student.pk])).context["form"]
        codes = {t.code for t in form.fields["document_type"].queryset}
        self.assertEqual(codes, {"FEERCPT", "INCOME", "SCHAPP", "UNDERTAKING"})

    def test_registrar_cannot_see_scholarship_documents(self):
        self.login(self.registrar)
        income = self.doc("INCOME")
        self.assertEqual(self.client.get(reverse("documents:open", args=[self.student.pk, income.pk])).status_code, 404)
        response = self.upload("INCOME")
        self.assertContains(response, "Choose a kind of document from the list.")

    def test_document_types_page_for_head_only(self):
        self.login(self.w.head_a)
        self.assertEqual(self.client.get(reverse("documents:types")).status_code, 200)
        self.login(self.registrar)
        self.assertEqual(self.client.get(reverse("documents:types")).status_code, 403)
