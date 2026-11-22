"""
"Move students to the next year", one class at a time.

Each studying student of the class gets a choice; the default is "Move up" (or "Completed
the course" for the last class of a course). Only exceptions need changing. A check page
shows the counts and the exceptions; nothing is saved before "Yes, save".
"""

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.core import audit
from apps.students import services as student_services
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import Enrolment, Section
from .services import NotAllowed, enrol

MOVE_UP, REPEAT, COMPLETED, LEFT = "move_up", "repeat", "completed", "left"
CHOICES = [
    (MOVE_UP, gettext_lazy("Move up")),
    (REPEAT, gettext_lazy("Repeat this class")),
    (COMPLETED, gettext_lazy("Completed the course")),
    (LEFT, gettext_lazy("Left the institute")),
]


def default_choice(school_class):
    return COMPLETED if school_class.is_last else MOVE_UP


def students_of(school_class, from_year, to_year):
    """Studying students of the class in `from_year` who have no class yet in `to_year`."""
    return (Student.objects.filter(status=StudentStatus.ACTIVE, enrolments__year=from_year,
                                   enrolments__ended_at__isnull=True, enrolments__school_class=school_class)
            .exclude(enrolments__year=to_year, enrolments__ended_at__isnull=True)
            .with_class(from_year).order_by("cur_section", "full_name").distinct())


def check(*, school_class, from_year, to_year, choices):
    """choices: {student id: choice}. Returns (summary, errors). Saves nothing."""
    errors = []
    if to_year == from_year:
        errors.append(_("Choose a different year to move the students to."))
    if to_year.is_closed:
        errors.append(_("%(year)s is closed.") % {"year": to_year.name})
    if not to_year.dates_set:
        errors.append(_("Fill in the first and last day of %(year)s first (Data tools → Academic years).") % {"year": to_year.name})
    students = list(students_of(school_class, from_year, to_year))
    counts = {key: 0 for key, _label in CHOICES}
    exceptions = []
    default = default_choice(school_class)
    for s in students:
        choice = choices.get(s.pk, default)
        counts[choice] += 1
        if choice != default:
            exceptions.append((s, dict(CHOICES)[choice]))
    if counts[MOVE_UP] and school_class.next_class is None:
        errors.append(_("“%(class)s” has no class to move up to. Set “Moves up to” on Data tools → Classes and sections, "
                        "or choose another option for these students.") % {"class": school_class.name})
    return {"students": students, "counts": counts, "exceptions": exceptions,
            "next_class": school_class.next_class, "labels": dict(CHOICES)}, errors


@transaction.atomic
def save(*, request, school_class, from_year, to_year, choices):
    summary, errors = check(school_class=school_class, from_year=from_year, to_year=to_year, choices=choices)
    if errors:
        raise NotAllowed(errors[0])
    default = default_choice(school_class)
    effective = from_year.end_date or timezone.localdate()
    for s in summary["students"]:
        choice = choices.get(s.pk, default)
        current = s.enrolments.filter(year=from_year, ended_at__isnull=True).select_related("section").first()
        section_name = current.section.name if current and current.section_id else None
        if choice in (MOVE_UP, REPEAT):
            target = school_class.next_class if choice == MOVE_UP else school_class
            section = Section.objects.filter(school_class=target, name=section_name).first() if section_name else None
            enrol(student=s, year=to_year, school_class=target, section=section, user=request.user,
                  how=Enrolment.How.MOVED_UP if choice == MOVE_UP else Enrolment.How.REPEATING)
        else:
            to_status = StudentStatus.ALUMNI if choice == COMPLETED else StudentStatus.LEFT
            student_services.change_status(request=request, student=s, to_status=to_status, effective_date=effective,
                                           reason=_("Moving students to %(year)s") % {"year": to_year.name})
    audit.record("students_moved_to_next_year", request=request, changes={
        "class": school_class.name, "from": from_year.name, "to": to_year.name,
        "counts": {k: v for k, v in summary["counts"].items()}})
    return summary["counts"]
