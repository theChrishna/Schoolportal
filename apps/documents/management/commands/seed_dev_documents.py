from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import RequestFactory

from apps.core import blank_mode
from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.documents import services, storage
from apps.documents.fake import fake_pdf, fake_png
from apps.documents.models import DocumentType, StudentDocument
from apps.documents.validation import check_file
from apps.students.models import Student


class Command(BaseCommand):
    help = (
        "Add the standard document types to every institute, and FAKE documents for the first "
        "students of each demo institute (development only). Safe to run again."
    )

    def add_arguments(self, parser):
        parser.add_argument("--students", type=int, default=8)

    def handle(self, students, **options):
        blank_mode.refuse_seeding("seed_dev_documents")
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        self.stdout.write(storage.ensure_bucket())
        User = get_user_model()
        for institute in Institute.objects.all():
            with tenant_scope(institute):
                added = services.add_standard_types()
                self.stdout.write(f"  {institute.name}: {added} document types added")
                if institute.group.slug != "demo" or StudentDocument.objects.exists():
                    continue
                uploader = None
                for role in ("registrar", "institute_head"):
                    uploader = uploader or User.objects.filter(
                        memberships__institute=institute, memberships__role=role, memberships__ended_at=None
                    ).first()
                if uploader is None:
                    self.stdout.write(f"  {institute.name}: no registrar or head to upload as, skipped")
                    continue
                request = RequestFactory().post("/")
                request.user = uploader
                request.tenant = type("T", (), {"institute": institute})()
                types = {t.code: t for t in DocumentType.objects.all()}
                count = 0
                for i, student in enumerate(Student.objects.order_by("admission_number")[:students]):
                    codes = ["PHOTO", "BIRTH", "MARKS", "TC", "FEERCPT"][: 2 + i % 4]
                    for code in codes:
                        if code == "PHOTO":
                            checked = check_file("photo.png", fake_png(student.full_name))
                        else:
                            checked = check_file(f"{code}.pdf", fake_pdf(f"{types[code].name} {student.admission_number}"))
                        services.upload(request=request, student=student, document_type=types[code], checked=checked)
                        count += 1
                self.stdout.write(f"  {institute.name}: {count} fake documents uploaded")
