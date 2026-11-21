import io
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.documents.fake import fake_pdf, fake_png
from apps.students.models import Student


class Command(BaseCommand):
    help = (
        "Write a FAKE zip of student documents for trying bulk upload. "
        "Use --errors to add broken entries so the check can be seen."
    )

    def add_arguments(self, parser):
        parser.add_argument("--institute", default="ARTS", help="Institute code whose students to use.")
        parser.add_argument("--students", type=int, default=20)
        parser.add_argument("--errors", type=int, default=0)
        parser.add_argument("--output", default="sample_documents.zip")

    def handle(self, institute, students, errors, output, **options):
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        inst = Institute.objects.filter(code=institute).first()
        if inst is None:
            raise CommandError(f"No institute with code {institute}.")
        with tenant_scope(inst):
            numbers = list(Student.objects.order_by("-admission_number").values_list("admission_number", flat=True)[:students])
        if not numbers:
            raise CommandError("That institute has no students. Run seed_dev_data first.")

        buf = io.BytesIO()
        count = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for number in numbers:
                zf.writestr(f"scans/{number}__ADDRESS.pdf", fake_pdf(f"Address proof {number}"))
                zf.writestr(f"scans/{number}__FEERCPT.pdf", fake_pdf(f"Fee receipt {number}"))
                count += 2
            first = numbers[0]
            broken = [
                ("random-scan.pdf", fake_pdf("no admission number in the name")),
                (f"NOPE-99999__TC.pdf", fake_pdf("unknown student")),
                (f"{first}__XYZ.pdf", fake_pdf("unknown type code")),
                (f"{first}__MARKS.pdf", b"MZ this is not really a PDF"),
                ("../outside.pdf", fake_pdf("unsafe path")),
                (f"{first}__PHOTO.pdf", fake_png("png named as pdf")),
            ]
            for name, data in broken[:errors]:
                zf.writestr(name, data)
        path = Path(settings.BASE_DIR) / Path(output).name
        path.write_bytes(buf.getvalue())
        self.stdout.write(self.style.SUCCESS(
            f"Wrote {count} fake documents for {len(numbers)} students of {inst.name}"
            f" (+{min(errors, len(broken))} broken) to {path.name}"
        ))
