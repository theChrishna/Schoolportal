from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.exports import to_csv, to_xlsx
from apps.students.fake import fake_students
from apps.students.importer import COLUMN_NAMES


class Command(BaseCommand):
    help = (
        "Write a FAKE student import file for trying the import page. "
        "Use --errors to add a few broken rows so the error check can be seen."
    )

    def add_arguments(self, parser):
        parser.add_argument("--rows", type=int, default=3000)
        parser.add_argument("--errors", type=int, default=0, help="Number of deliberately broken rows.")
        parser.add_argument("--prefix", default="SAMPLE", help="Admission number prefix.")
        parser.add_argument("--output", default="sample_students.xlsx", help=".xlsx or .csv, in the project folder.")

    def handle(self, rows, errors, prefix, output, **options):
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        path = Path(settings.BASE_DIR) / Path(output).name
        data = [[s[c] for c in COLUMN_NAMES] for s in fake_students(rows, prefix)]

        broken = [
            lambda r: r.__setitem__(1, ""),                      # missing full_name
            lambda r: r.__setitem__(4, "31-02-2006"),            # impossible date
            lambda r: r.__setitem__(12, "12345"),                # short guardian phone
            lambda r: r.__setitem__(0, data[0][0]),              # duplicate admission number
            lambda r: r.__setitem__(5, "unknown"),               # bad gender
        ]
        for i in range(min(errors, len(data) - 1)):
            broken[i % len(broken)](data[-(i + 1)])

        content = to_csv(COLUMN_NAMES, data) if path.suffix == ".csv" else to_xlsx(COLUMN_NAMES, data, "Students")
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(content)
        self.stdout.write(self.style.SUCCESS(f"Wrote {rows} fake rows ({errors} broken) to {path.name}"))
