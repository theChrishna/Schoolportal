"""
A new admission with its fee, in one step (all or nothing): the student, their class for the current year, the optional
fees they take, their fee charges (same rules as "Create the fee charges"), and the fee for the year: the fee structure,
or an agreed total (apps/fees/agreements.py). The first deposit is never recorded here: it is a normal receipt taken
at Collect fees, where the person is taken next (apps/students/views.py).
"""

from django.db import transaction

from apps.academics.models import Enrolment

from . import agreements
from .models import FeeAgreement
from .services import charge_student


@transaction.atomic
def admit(*, request, data, guardian, school_class, section, how, year, takes=(), basis=FeeAgreement.Basis.STRUCTURE,
          total=None, by_kind=None, reason_kind="", reason=""):
    from apps.students import services as students

    student = students.create_student(request=request, data=data, guardian=guardian, school_class=school_class,
                                      section=section, how=how or Enrolment.How.ADMITTED)
    agreement = None
    if school_class is not None and year is not None:
        agreements.set_optional_fees(user=request.user, student=student, year=year, heads=takes)
        charge_student(request=request, student=student, year=year, school_class=school_class)
        agreement = agreements.record(request=request, student=student, year=year, basis=basis, total=total,
                                      by_kind=by_kind, reason_kind=reason_kind, reason=reason)
    return student, agreement
