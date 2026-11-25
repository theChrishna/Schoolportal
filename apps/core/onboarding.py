"""
Starting from nothing (docs/first-run.md): the organisation, its institutes, and the setup checklist.

- `needs_first_run()`: no group exists yet, so the platform admin is led to "Let's set up your organisation".
- `create_organisation()` makes the group and its first institute; `create_institute()` adds one institute to a
  group and is what "Add an institute" (docs/TODO.md, next step) will use for the second and later ones.
- `checklist()` says, for the active institute, which setup steps are done. It is worked out from the data each
  time, so nothing extra is stored and it can never disagree with the setup pages.

In blank mode (PORTAL_MODE=blank) the group made here is marked as demo, so the platform admin's full access mode
works in it. In any other mode it never is.
"""

from dataclasses import dataclass

from django.db import transaction
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from . import audit, blank_mode
from .models import Group, Institute
from .roles import Perm, Role


def needs_first_run():
    return not Group.objects.exists()


@transaction.atomic
def create_institute(request, group, *, name, code):
    institute = Institute.objects.create(group=group, name=name.strip(), code=code.strip().upper())
    audit.record("institute_created", request=request, target=institute, institute=institute, group=group,
                 changes={"name": institute.name, "code": institute.code})
    return institute


@transaction.atomic
def create_organisation(request, *, group_name, slug, institute_name, institute_code):
    """The first group and its first institute, in one step. Returns (group, institute)."""
    group = Group(name=group_name.strip(), slug=slug)
    group.is_demo = blank_mode.is_on()  # blank mode only: a test copy, so full access mode may work here
    group.save()
    audit.record("group_created", request=request, target=group, institute=None, group=group,
                 changes={"name": group.name, "short_name": group.slug, "demo": group.is_demo})
    institute = create_institute(request, group, name=institute_name, code=institute_code)
    return group, institute


# --- The setup checklist of one institute ---------------------------------------------------------------------


@dataclass
class Step:
    key: str
    title: str
    text: str
    url_name: str
    perm: str  # who can do this step (permission in the institute); None = see `can_do`
    done: bool = False
    optional: bool = False
    first: str = ""  # what must be done before, in plain words (empty when nothing is missing)
    can_do: bool = False

    @property
    def url(self):
        return reverse(self.url_name)


def _done(request):
    """What is set up in the active institute (call with the tenant scope set, as in a request)."""
    from apps.academics.models import AcademicYear, SchoolClass
    from apps.documents.models import DocumentType
    from apps.fees.models import FeeRate
    from apps.finance.models import MoneyAccount, ReceiptDetails
    from apps.staff.models import Department, Holiday, LeaveType, LeaveYear, WorkingWeek
    from apps.students.models import Student

    from .models import Membership

    institute = request.tenant.institute
    year = AcademicYear.objects.filter(is_current=True).first()
    return {
        "year": year is not None,
        "classes": SchoolClass.objects.exists(),
        "fees": year is not None and FeeRate.objects.filter(year=year).exists(),
        "receipt_details": ReceiptDetails.objects.exists(),
        "bank": MoneyAccount.objects.filter(kind=MoneyAccount.Kind.BANK).exists(),
        "documents": DocumentType.objects.exists(),
        "departments": Department.objects.exists(),
        "working_days": WorkingWeek.objects.exists(),
        "holidays": Holiday.objects.exists(),
        "leave_kinds": LeaveType.objects.exists(),
        "leave_year": LeaveYear.objects.filter(is_current=True).exists(),
        "people": Membership.objects.active().filter(institute=institute, role=Role.INSTITUTE_HEAD).exists(),
        "students": Student.objects.exists(),
    }


def checklist(request):
    """The steps to set up the active institute, in order, each with done / not yet and who can do it."""
    done = _done(request)
    steps = [
        Step("year", _("Academic year"), _("The first and last day of the year, and which year is the current one."),
             "academics:years", Perm.ACADEMICS_SETUP),
        Step("classes", _("Classes and sections"), _("The classes, their sections, and which class each one moves up to."),
             "academics:classes", Perm.ACADEMICS_SETUP),
        Step("fees", _("Fee structure"), _("Kinds of fee, instalment plans and the fee of each class for the current year."),
             "fees:setup", Perm.FEES_SETUP),
        Step("receipt_details", _("Details printed on receipts"),
             _("The institute's legal name, address and phone number at the top of each receipt."),
             "finance:receipt_details", Perm.FINANCE_SETUP),
        Step("bank", _("Bank accounts"), _("The institute's bank accounts. Cash in hand and cheques waiting to clear "
                                           "need nothing: the portal keeps those by itself."), "finance:accounts", Perm.FINANCE_SETUP),
        Step("documents", _("Documents we collect"), _("Which documents every student must give."),
             "documents:types", Perm.DOCUMENTS_TYPES),
        Step("departments", _("Departments and designations"), _("The lists used on staff records."),
             "staff:departments", Perm.STAFF_LISTS),
        Step("working_days", _("Working days of the week"), _("Which days are working days, and the Saturday rule."),
             "staff:working_days", Perm.STAFF_SETUP),
        Step("holidays", _("Holidays"), _("The holiday list of the year."), "staff:holidays", Perm.STAFF_LISTS),
        Step("leave_kinds", _("Kinds of leave"), _("Casual, earned, medical leave and others: days a year and the rules."),
             "staff:leave_kinds", Perm.STAFF_SETUP),
        Step("leave_year", _("Leave year"), _("The first and last day of the leave year."), "staff:leave_year",
             Perm.STAFF_SETUP),
        Step("people", _("People with access"), _("The head of the institute and the office staff who will use the "
                                                  "portal. The system administrator adds them."),
             "core:access_list", Perm.ACCESS_VIEW),
        Step("students", _("Move in the existing students"), _("For an institute that already has students: add "
                                                               "them from an Excel or CSV file. Not needed for a new "
                                                               "institute."),
             "students:import", Perm.STUDENTS_IMPORT, optional=True),
    ]
    needs = {
        "fees": [("year", _("the academic year")), ("classes", _("the classes"))],
        "students": [("classes", _("the classes"))],
    }
    for step in steps:
        step.done = done[step.key]
        missing = [words for key, words in needs.get(step.key, []) if not done[key]]
        if missing and not step.done:
            step.first = _("First add %(things)s.") % {"things": _(" and ").join(str(m) for m in missing)}
        if step.key == "people":
            step.can_do = request.tenant.can_view_access_page
        else:
            step.can_do = request.tenant.can(step.perm)
    return steps


def progress(steps):
    """(done, total) counting only the steps that are not optional."""
    needed = [s for s in steps if not s.optional]
    return sum(s.done for s in needed), len(needed)


def can_see_checklist(request):
    """The chairman, the head and the platform admin in full access mode: those who set an institute up."""
    return request.tenant.institute is not None and request.tenant.can(Perm.ACADEMICS_SETUP)


# --- What is missing before a list can fill (for the empty lists of each module) ----------------------------------


def basics_missing():
    """
    The first of the academic year and the classes that is not set up yet in the active institute, as
    {"what": ..., "url": ..., "label": ...} for an empty list ("First add the academic year"), or None when both exist.
    Many lists stay empty until these two exist: students, fees, exams, scholarships.
    """
    from apps.academics.models import AcademicYear, SchoolClass

    if not AcademicYear.objects.filter(is_current=True).exists():
        return {"what": _("There is no current academic year yet."), "url": reverse("academics:years"),
                "label": _("Add the academic year")}
    if not SchoolClass.objects.exists():
        return {"what": _("There are no classes yet."), "url": reverse("academics:classes"),
                "label": _("Add the classes")}
    return None
