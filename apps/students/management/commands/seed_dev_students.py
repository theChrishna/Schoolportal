import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core import blank_mode
from apps.core import audit
from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.academics.models import AcademicYear, SchoolClass, Section
from apps.students.fake import CLASSES, SECTIONS, fake_students
from apps.students.importer import check_rows, create_students
from apps.students.models import Student


class Command(BaseCommand):
    help = "Add FAKE students and guardians to each demo institute that has none (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--per-institute", type=int, default=40)

    @transaction.atomic
    def handle(self, per_institute, **options):
        blank_mode.refuse_seeding("seed_dev_students")
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        for seed, institute in enumerate(Institute.objects.filter(group__slug="demo"), start=1):
            with tenant_scope(institute):
                if Student.objects.exists():
                    self.stdout.write(f"  {institute.name}: already has students, skipped")
                    continue
                self._year_and_classes()
                results = check_rows(list(fake_students(per_institute, institute.code, seed=seed)))
                bad = [r for r in results if r["errors"]]
                if bad:
                    raise CommandError(f"Fake data failed the import check: {bad[0]['errors']}")
                created, guardians = create_students([r["clean"] for r in results])
                audit.record("students_imported", actor_email="system: seed_dev_students",
                             changes={"students": created, "guardians_used": guardians})
                self.stdout.write(f"  {institute.name}: {created} fake students, {guardians} guardians")

    def _year_and_classes(self):
        """FAKE academic year (dates chosen for the demo only) and the demo classes."""
        year, _new = AcademicYear.objects.get_or_create(
            name="2026-27", defaults={"start_date": datetime.date(2026, 6, 1), "end_date": datetime.date(2027, 5, 31)})
        if not year.dates_set:
            year.start_date, year.end_date = datetime.date(2026, 6, 1), datetime.date(2027, 5, 31)
            year.save()
        if not AcademicYear.objects.filter(is_current=True).exists():
            year.is_current = True
            year.save()
        def next_name(name):
            stem, _sep, n = name.rpartition(" ")
            return f"{stem} {int(n) + 1}" if n.isdigit() else None

        for position, name in enumerate(CLASSES, start=1):
            SchoolClass.objects.get_or_create(name=name, defaults={
                "position": position * 10, "is_last": next_name(name) not in CLASSES})
        for name in CLASSES:
            c = SchoolClass.objects.get(name=name)
            nxt = SchoolClass.objects.filter(name=next_name(name)).first()
            if nxt and not c.next_class_id:
                c.next_class = nxt
                c.save()
            for section in SECTIONS:
                Section.objects.get_or_create(school_class=c, name=section)
