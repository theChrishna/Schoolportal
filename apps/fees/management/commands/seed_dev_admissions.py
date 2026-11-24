"""
FAKE demo admissions with agreed fees (development only), in the demo institute that has a fee set up:
- one admission at the standard fee (added by the registrar),
- one with a lower fee within the limit (added by the head; takes effect at once),
- one with a lower fee above the limit (added by the registrar, agreed by the accountant on the Fees tab; waiting
  for the head or the chairman to approve).
The demo limit is ₹3,000 (a demo setting, not the draft default of ₹0).
"""

import datetime
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import RequestFactory

from apps.academics.models import Enrolment, SchoolClass
from apps.academics.services import current_year
from apps.core.models import Institute
from apps.core.tenancy import tenant_scope
from apps.fees import agreements
from apps.fees.admission import admit
from apps.fees.models import AgreedFeeRule, FeeRate
from apps.students.models import Student

DEMO = [
    # number, name, added by, agreed by (None = at admission), tuition agreed (None = standard), reason
    ("{code}-ADM-1", "Demo Standard Fakename", "registrar", None, None, None),
    ("{code}-ADM-2", "Demo Within Fakename", "head", None, Decimal("-2000"), ("sibling", "Elder sister in BA Year 2 (fake)")),
    ("{code}-ADM-3", "Demo Waiting Fakename", "registrar", "accountant", Decimal("-6000"), ("staff_ward", "Father works in the library (fake)")),
]


class Command(BaseCommand):
    help = "Add three FAKE demo admissions with agreed fees (development only)."

    def handle(self, **options):
        if not settings.DEBUG:
            raise CommandError("Fake data is for development only (DJANGO_DEBUG is off).")
        users = get_user_model().objects
        for institute in Institute.objects.filter(group__slug="demo"):
            with tenant_scope(institute):
                year = current_year()
                rate = FeeRate.objects.filter(year=year, head__name="Tuition fee").select_related("school_class").first() if year else None
                if rate is None:
                    self.stdout.write(f"  {institute.name}: no tuition fee set up for the current year, skipped")
                    continue
                code = institute.code.lower()
                people = {k: users.filter(email=f"{k}.{code}@example.test").first() for k in ("registrar", "head", "accountant")}
                if not all(people.values()):
                    self.stdout.write(f"  {institute.name}: demo accounts missing, skipped")
                    continue
                if not AgreedFeeRule.objects.exists():
                    AgreedFeeRule.objects.create(effective_from=year.start_date, approve_up_to=Decimal("3000"))
                for number, name, added_by, agreed_by, less, why in DEMO:
                    number = number.format(code=institute.code)
                    if Student.objects.filter(admission_number=number).exists():
                        continue
                    request = RequestFactory().post("/")
                    request.user = people[added_by]
                    lines = agreements.with_agreed(agreements.standard_lines(year, rate.school_class),
                                                   {rate.head_id: rate.amount + less} if less and agreed_by is None else {})
                    student, _a = admit(request=request, data={
                        "admission_number": number, "full_name": name, "date_of_birth": datetime.date(2008, 5, 1),
                        "admission_date": year.start_date, "status": "active"}, guardian=None,
                        school_class=rate.school_class, section=None, how=Enrolment.How.ADMITTED, year=year,
                        lines=lines, reason_kind=why[0] if why else "", reason=why[1] if why else "")
                    if agreed_by:
                        request.user = people[agreed_by]
                        agreements.record(request=request, student=student, year=year, reason_kind=why[0], reason=why[1],
                                          lines=agreements.with_agreed(agreements.standard_lines(year, rate.school_class),
                                                                       {rate.head_id: rate.amount + less}))
                    self.stdout.write(f"  {institute.name}: {name} ({number})")
