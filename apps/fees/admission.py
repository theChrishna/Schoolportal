"""
A new admission with its fee, in one step (all or nothing): the student, their class for the current year, the optional
fees they take, their fee charges (same rules as "Create the fee charges"), and an agreed fee if one was agreed.
"""

from django.db import transaction

from apps.academics.models import Enrolment

from . import agreements
from .services import charge_student


@transaction.atomic
def admit(*, request, data, guardian, school_class, section, how, year, takes=(), lines=(), reason_kind="", reason=""):
    from apps.students import services as students

    student = students.create_student(request=request, data=data, guardian=guardian, school_class=school_class,
                                      section=section, how=how or Enrolment.How.ADMITTED)
    agreement = None
    if school_class is not None and year is not None:
        agreements.set_optional_fees(user=request.user, student=student, year=year, heads=takes)
        charge_student(request=request, student=student, year=year, school_class=school_class)
        if lines and agreements.totals(lines)["differs"]:
            agreement = agreements.record(request=request, student=student, year=year, lines=lines,
                                          reason_kind=reason_kind, reason=reason)
    return student, agreement
