import datetime
import io
import zipfile

from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.core.tenancy import tenant_scope
from apps.documents.bulk import clear_expired_bulk_uploads
from apps.documents.fake import fake_pdf, fake_png
from apps.documents.models import BulkUpload, DocumentVersion, StudentDocument

from .test_documents import DocumentTestBase


def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return SimpleUploadedFile("scans.zip", buf.getvalue(), content_type="application/zip")


class BulkUploadTests(DocumentTestBase):
    def setUp(self):
        self.login(self.w.head_a)  # bulk upload is a Data tool: chairman and head only

    def upload_zip(self, entries):
        response = self.client.post(reverse("documents:bulk"), {"file": make_zip(entries)})
        with tenant_scope(self.w.a):
            return response, BulkUpload.objects.order_by("-id").first()

    def test_valid_zip_previews_then_adds_documents(self):
        self.upload("BIRTH")  # existing single-file document: the zip adds version 2
        response, batch = self.upload_zip([
            ("folder/A-1__BIRTH.pdf", fake_pdf("birth v2")),
            ("A-1__PHOTO.png", fake_png()),
            ("A-1__FEERCPT.pdf", fake_pdf("receipt")),
            ("__MACOSX/._A-1__PHOTO.png", b"junk"),  # ignored
        ])
        self.assertRedirects(response, reverse("documents:bulk_preview", args=[batch.pk]))
        self.assertEqual((batch.row_count, batch.error_count, batch.warning_count), (3, 0, 1))
        self.assertTrue(storages["documents"].exists(batch.zip_key))

        self.client.post(reverse("documents:bulk_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(StudentDocument.objects.filter(student=self.student).count(), 3)
            birth = self.doc("BIRTH")
            self.assertEqual(birth.current_version.version_number, 2)
            batch.refresh_from_db()
            self.assertEqual((batch.state, batch.rows, batch.zip_key, batch.imported_count), ("imported", [], "", 3))
            for v in DocumentVersion.objects.all():
                self.assertTrue(storages["documents"].exists(v.storage_key))

    def test_problems_are_reported_and_block_saving(self):
        _, batch = self.upload_zip([
            ("random.pdf", fake_pdf()),                     # bad name
            ("NOPE-9__TC.pdf", fake_pdf()),                 # unknown student
            ("A-1__XYZ.pdf", fake_pdf()),                   # unknown type code
            ("A-1__MARKS.pdf", b"MZ not a pdf"),            # fake content
            ("../evil.pdf", fake_pdf()),                    # unsafe path
            ("A-1__TC.pdf", fake_pdf()),
            ("again/A-1__TC.pdf", fake_pdf()),              # same single type twice
            ("B-1__TC.pdf", fake_pdf()),                    # student of another institute
        ])
        self.assertEqual(batch.error_count, 7)
        errors = {r["entry"]: " ".join(r["errors"]) for r in batch.rows}
        self.assertIn("unsafe way", errors["../evil.pdf"])
        self.assertIn("No student has the admission number B-1", errors["B-1__TC.pdf"])

        self.client.post(reverse("documents:bulk_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            self.assertFalse(StudentDocument.objects.exists())

    def test_cancel_and_expiry_delete_the_held_zip(self):
        _, batch = self.upload_zip([("A-1__TC.pdf", fake_pdf())])
        key = batch.zip_key
        self.client.post(reverse("documents:bulk_cancel", args=[batch.pk]))
        self.assertFalse(storages["documents"].exists(key))

        _, batch2 = self.upload_zip([("A-1__TC.pdf", fake_pdf())])
        with tenant_scope(self.w.a):
            BulkUpload.objects.filter(pk=batch2.pk).update(created_at=timezone.now() - datetime.timedelta(hours=25))
        self.assertEqual(clear_expired_bulk_uploads(), 1)
        self.assertFalse(storages["documents"].exists(batch2.zip_key))
        with tenant_scope(self.w.a):
            batch2.refresh_from_db()
            self.assertEqual((batch2.state, batch2.rows), ("expired", []))

    def test_not_a_zip(self):
        response = self.client.post(reverse("documents:bulk"),
                                    {"file": SimpleUploadedFile("x.zip", b"not a zip at all")})
        self.assertContains(response, "This is not a zip file, or it is damaged.")

    def test_registrar_cannot_use_bulk_upload(self):
        self.login(self.registrar)
        self.assertEqual(self.client.get(reverse("documents:bulk")).status_code, 403)
