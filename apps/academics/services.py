"""Academic years, classes and enrolments: every change goes through here (with the activity log)."""

from django.db import transaction
from django.utils.translation import gettext as _

from apps.core import audit

from .models import AcademicYear, Enrolment, SchoolClass, Section


class NotAllowed(Exception):
    pass


def current_year():
    return AcademicYear.objects.filter(is_current=True).first()


def require_current_year():
    year = current_year()
    if year is None:
        raise NotAllowed(_("There is no current academic year yet. The chairman or head sets it on "
                           "Data tools → Academic years."))
    return year


# --- "Class and section" as one choice in forms -------------------------------------------------


def class_choices(active_only=True):
    """[("c:<id>", "BA Year 1"), ("s:<id>", "BA Year 1 – A"), ...] for one simple drop-down list."""
    classes = SchoolClass.objects.filter(is_active=True) if active_only else SchoolClass.objects.all()
    sections = {}
    for section in Section.objects.filter(school_class__in=classes).order_by("name"):
        sections.setdefault(section.school_class_id, []).append(section)
    choices = []
    for c in classes:
        choices.append((f"c:{c.pk}", c.name))
        choices += [(f"s:{s.pk}", f"{c.name} – {s.name}") for s in sections.get(c.pk, [])]
    return choices


def parse_class_choice(value):
    kind, _sep, pk = (value or "").partition(":")
    if not pk.isdigit():
        raise ValueError("bad class choice")
    if kind == "s":
        section = Section.objects.select_related("school_class").get(pk=int(pk))
        return section.school_class, section
    return SchoolClass.objects.get(pk=int(pk)), None


def choice_value(enrolment):
    if enrolment is None:
        return ""
    return f"s:{enrolment.section_id}" if enrolment.section_id else f"c:{enrolment.school_class_id}"


# --- Enrolments ------------------------------------------------------------------------------------


@transaction.atomic
def enrol(*, student, year, school_class, section=None, how=Enrolment.How.ADMITTED, user=None, reason=""):
    """Put a student in a class for a year. An existing enrolment for that year is ended, not changed."""
    if section is not None and section.school_class_id != school_class.pk:
        raise NotAllowed(_("This section belongs to another class."))
    current = Enrolment.objects.filter(student=student, year=year, ended_at__isnull=True).first()
    if current:
        current.end(user)
    enrolment = Enrolment.objects.create(student=student, year=year, school_class=school_class, section=section,
                                         how=how, reason=reason, created_by=user)
    student.__dict__.pop("current_enrolment", None)
    return enrolment


@transaction.atomic
def change_class(*, request, student, school_class, section, reason):
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    year = require_current_year()
    before = student.class_section
    enrol(student=student, year=year, school_class=school_class, section=section,
          how=Enrolment.How.BY_HAND, user=request.user, reason=reason)
    audit.record("student_class_changed", request=request, target=student,
                 changes={"year": year.name, "from": before, "to": student.class_section, "reason": reason[:200]})


# --- Years ------------------------------------------------------------------------------------------


@transaction.atomic
def set_current(*, request, year):
    if not year.dates_set:
        raise NotAllowed(_("Fill in the first and last day of %(year)s first.") % {"year": year.name})
    if year.is_closed:
        raise NotAllowed(_("A closed year cannot be the current year."))
    AcademicYear.objects.filter(is_current=True).update(is_current=False)
    year.is_current = True
    year.save(update_fields=["is_current", "updated_at"])
    audit.record("academic_year_set_current", request=request, target=year)


@transaction.atomic
def close_year(*, request, year):
    if year.is_current:
        raise NotAllowed(_("The current year cannot be closed. Make another year current first."))
    year.is_closed = True
    year.save(update_fields=["is_closed", "updated_at"])
    audit.record("academic_year_closed", request=request, target=year)
