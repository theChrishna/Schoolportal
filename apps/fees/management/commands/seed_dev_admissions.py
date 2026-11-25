"""
FAKE demo admissions with agreed totals (development only), in the demo institutes that have a fee set up:
- ADM-1 at the fee structure (added by the registrar, who cannot agree a total),
- ADM-2 a lower total within the limit (added by the head; takes effect at once),
- ADM-3 a lower total above the limit (added by the registrar, changed by the accountant on the Fees tab; waiting
  for the head or the chairman),
- ADM-4 a higher total (added by the head; a higher total always waits in the demo),
- ADM-5 a lower total split by kind of fee by hand (added by the head; within the limit),
- ADM-6 at the fee structure with a first deposit of ₹5,000 in cash, taken by the cashier through the usual Collect
  fees service, so it has a normal receipt and goes into the cashier's hand-over.
The demo limits are ₹3,000 less and ₹0 more (demo settings, not the draft default of ₹0 less).
"""

import datetime
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import RequestFactory
from django.utils import timezone

from apps.core import blank_mode
from apps.academics.models import Enrolment
from apps.academics.services import current_year
from apps.core.models import Institute
from apps.core.middleware import TenantContext
from apps.core.tenancy import tenant_scope
from apps.fees import agreements
from apps.fees.admission import admit
from apps.fees.models import AgreedFeeRule, FeeAgreement, FeeRate
from apps.students.models import Student

AGREED, STRUCTURE = FeeAgreement.Basis.AGREED, FeeAgreement.Basis.STRUCTURE
# number, name, added by, change (total − standard; None = fee structure), reason, split by hand, deposit
DEMO = [
    ("{code}-ADM-1", "Demo Standard Fakename", "registrar", None, None, False, None),
    ("{code}-ADM-2", "Demo Within Fakename", "head", Decimal("-2000"), ("sibling", "Elder sister in BA Year 2 (fake)"), False, None),
    ("{code}-ADM-3", "Demo Waiting Fakename", "registrar", Decimal("-6000"), ("staff_ward", "Father works in the library (fake)"), False, None),
    ("{code}-ADM-4", "Demo Higher Fakename", "head", Decimal("1500"), ("other", "Extra coaching agreed with the family (fake)"), False, None),
    ("{code}-ADM-5", "Demo Bykind Fakename", "head", Decimal("-1000"), ("agreed", "Less on the tuition fee only (fake)"), True, None),
    ("{code}-ADM-6", "Demo Deposit Fakename", "head", None, None, False, Decimal("5000")),
]


class Command(BaseCommand):
    help = "Add six FAKE demo admissions with agreed totals (development only)."

    def handle(self, **options):
        blank_mode.refuse_seeding("seed_dev_admissions")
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
                people = {k: users.filter(email=f"{k}.{code}@example.test").first()
                          for k in ("registrar", "head", "accountant", "cashier")}
                if not all(people[k] for k in ("registrar", "head", "accountant")):
                    self.stdout.write(f"  {institute.name}: demo accounts missing, skipped")
                    continue
                if not AgreedFeeRule.objects.exists():
                    AgreedFeeRule.objects.create(effective_from=year.start_date, approve_up_to=Decimal("3000"))
                for number, name, added_by, change, why, by_hand, deposit in DEMO:
                    number = number.format(code=institute.code)
                    if Student.objects.filter(admission_number=number).exists():
                        continue
                    student = self._admit(institute, year, rate, people, number, name, added_by, change, why, by_hand)
                    if deposit and people["cashier"]:
                        self._deposit(institute, people["cashier"], student, deposit)
                    self.stdout.write(f"  {institute.name}: {name} ({number})")

    def _request(self, institute, user):
        request = RequestFactory().post("/")
        request.user = user
        request.tenant = TenantContext(user, institute, [institute])
        return request

    def _admit(self, institute, year, rate, people, number, name, added_by, change, why, by_hand):
        request = self._request(institute, people[added_by])
        rows = agreements.cells(year, rate.school_class)
        standard = agreements.total_of(rows)
        at_admission = change is not None and added_by != "registrar"
        by_kind = None
        if at_admission and by_hand:
            by_kind = {h["head"].pk: h["standard"] + (change if h["head"].pk == rate.head_id else 0)
                       for h in agreements.by_head(rows)}
        student, _a = admit(request=request, data={
            "admission_number": number, "full_name": name, "date_of_birth": datetime.date(2008, 5, 1),
            "admission_date": year.start_date, "status": "active"}, guardian=None,
            school_class=rate.school_class, section=None, how=Enrolment.How.ADMITTED, year=year,
            basis=AGREED if at_admission else STRUCTURE, total=standard + change if at_admission else None,
            by_kind=by_kind, reason_kind=why[0] if at_admission else "", reason=why[1] if at_admission else "")
        if change is not None and not at_admission:  # changed afterwards on the Fees tab by the accountant
            request = self._request(institute, people["accountant"])
            agreements.record(request=request, student=student, year=year, basis=AGREED, total=standard + change,
                              reason_kind=why[0], reason=why[1], replaces=agreements.in_force(student, year))
        return student

    def _deposit(self, institute, cashier, student, amount):
        from apps.finance import services as money

        money.record_payment(request=self._request(institute, cashier), student=student, amount=amount, kind="cash",
                             received_on=timezone.localdate(), paid_by="Demo Parent Fakename")
