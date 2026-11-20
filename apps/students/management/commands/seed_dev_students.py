from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import audit
from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.students.fake import fake_students
from apps.students.importer import check_rows, create_students
from apps.students.models import Student


class Command(BaseCommand):
    help = "Add FAKE students and guardians to each demo institute that has none (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--per-institute", type=int, default=40)

    @transaction.atomic
    def handle(self, per_institute, **options):
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        for seed, institute in enumerate(Institute.objects.filter(group__slug="demo"), start=1):
            with tenant_scope(institute):
                if Student.objects.exists():
                    self.stdout.write(f"  {institute.name}: already has students, skipped")
                    continue
                results = check_rows(list(fake_students(per_institute, institute.code, seed=seed)))
                bad = [r for r in results if r["errors"]]
                if bad:
                    raise CommandError(f"Fake data failed the import check: {bad[0]['errors']}")
                created, guardians = create_students([r["clean"] for r in results])
                audit.record("students_imported", actor_email="system: seed_dev_students",
                             changes={"students": created, "guardians_used": guardians})
                self.stdout.write(f"  {institute.name}: {created} fake students, {guardians} guardians")
