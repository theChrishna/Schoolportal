import datetime
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.test import RequestFactory

from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.scholarships import services
from apps.scholarships.models import Application, Scheme
from apps.students.models import Student


class Command(BaseCommand):
    help = "Add a FAKE scholarship scheme and applications at different stages to each demo institute (development only)."

    @transaction.atomic
    def handle(self, **options):
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        User = get_user_model()
        for institute in Institute.objects.filter(group__slug="demo"):
            with tenant_scope(institute):
                if Application.objects.exists():
                    self.stdout.write(f"  {institute.name}: already has scholarships, skipped")
                    continue
                head = User.objects.filter(memberships__institute=institute, memberships__role="institute_head",
                                           memberships__ended_at=None).first()
                if head is None:
                    continue
                request = RequestFactory().post("/")
                request.user = head
                scheme = Scheme.objects.create(name="Fake Post-matric Scholarship", code="POSTMATRIC",
                                               funder="Fake State Government",
                                               rules="FAKE: the student must sit the main university exam; if absent, the money is paid back.")
                students = list(Student.objects.filter(status="active").order_by("admission_number")[:10])
                for i, student in enumerate(students):
                    app = services.create_application(request=request, student=student, scheme=scheme,
                                                      academic_year="2026-27", applied_on=datetime.date(2026, 7, 1))
                    if i >= 2:
                        services.change_status(request=request, application=app, to_status="under_review")
                    if i >= 4:
                        services.change_status(request=request, application=app, to_status="approved",
                                               amount_sanctioned=Decimal("12000"), sanction_reference=f"FAKE-SL-{i:03d}")
                    if i >= 6:
                        services.record_payment(request=request, application=app, amount=Decimal("12000"),
                                                paid_on=datetime.date(2026, 9, 15), reference=f"FAKE-TXN-{i:03d}")
                self.stdout.write(f"  {institute.name}: 1 fake scheme, {len(students)} fake applications")
