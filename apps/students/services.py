"""
All writes to students and guardians go through these functions, so the audit log
and the rules (status changes, guardian matching) are applied in one place.

Audit entries record what changed (field names), not personal values.
"""

import re

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit

from .models import Guardian, Relation, Student, StudentGuardian, StudentStatusChange
from .status import can_change


def clean_text(value):
    """Trim and collapse inner spaces: '  BA   Year 2 ' -> 'BA Year 2'."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_phone(value):
    """
    Return a 10-digit Indian mobile number, or "" if blank.
    Accepts spaces, dashes, a +91/91 prefix or a leading 0. Raises ValueError otherwise.
    """
    raw = str(value or "").strip()
    if raw.endswith(".0"):  # numbers read from Excel cells
        raw = raw[:-2]
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(_("The phone number must have 10 digits, for example 9876543210."))
    return digits


def find_or_create_guardian(*, full_name, phone, **extra):
    """
    Reuse a guardian in the current institute with the same name (any letter case)
    and phone, so siblings share one guardian record. Returns (guardian, created).
    """
    full_name = clean_text(full_name)
    existing = Guardian.objects.filter(phone=phone, full_name__iexact=full_name).first()
    if existing:
        return existing, False
    return Guardian.objects.create(full_name=full_name, phone=phone, **extra), True


def link_guardian(student, guardian, relation=Relation.GUARDIAN, make_primary=False):
    """Link a guardian to a student. The first guardian becomes the primary contact."""
    link = StudentGuardian.objects.filter(student=student, guardian=guardian).first()
    if link:
        return link, False
    has_primary = StudentGuardian.objects.filter(student=student, is_primary_contact=True).exists()
    if make_primary and has_primary:
        StudentGuardian.objects.filter(student=student, is_primary_contact=True).update(
            is_primary_contact=False
        )
    link = StudentGuardian.objects.create(
        student=student,
        guardian=guardian,
        relation=relation,
        is_primary_contact=make_primary or not has_primary,
    )
    return link, True


@transaction.atomic
def create_student(*, request, data, guardian=None, school_class=None, section=None, how=None):
    """
    Create a student in a class for the current academic year, with an optional first
    guardian dict(full_name, phone, relation).
    """
    from apps.academics.services import enrol, require_current_year

    year = require_current_year()
    student = Student.objects.create(**data)
    if school_class is not None:
        kwargs = {"how": how} if how else {}
        enrol(student=student, year=year, school_class=school_class, section=section, user=request.user, **kwargs)
    audit.record("student_created", request=request, target=student, changes={"admission": how} if how else None)
    if guardian:
        g, created = find_or_create_guardian(full_name=guardian["full_name"], phone=guardian["phone"])
        link_guardian(student, g, guardian.get("relation") or Relation.GUARDIAN)
        audit.record(
            "guardian_linked",
            request=request,
            target=student,
            changes={"guardian_id": g.pk, "new_guardian": created},
        )
    return student


def record_update(request, obj, changed_fields):
    if changed_fields:
        audit.record(
            f"{obj._meta.model_name}_updated",
            request=request,
            target=obj,
            changes={"fields": list(changed_fields)},
        )


class StatusChangeRefused(ValueError):
    """A study-status change was refused; the message says why, in plain words."""


# Other parts of the portal can refuse a study-status change (for example scholarships:
# no "Added by mistake" while a scholarship is active). Each guard is a function
# (student, to_status) -> message or None, registered in that app's AppConfig.ready().
STATUS_CHANGE_GUARDS = []


@transaction.atomic
def change_status(*, request, student, to_status, effective_date, reason):
    if not can_change(student.status, to_status):
        raise StatusChangeRefused(_("This change of study status is not allowed."))
    for guard in STATUS_CHANGE_GUARDS:
        message = guard(student, to_status)
        if message:
            raise StatusChangeRefused(message)
    from_status = student.status
    StudentStatusChange.objects.create(
        student=student,
        from_status=from_status,
        to_status=to_status,
        effective_date=effective_date,
        reason=reason,
        changed_by=request.user,
    )
    student.status = to_status
    student.status_changed_at = timezone.now()
    student.save(update_fields=["status", "status_changed_at", "updated_at"])
    audit.record(
        "student_status_changed",
        request=request,
        target=student,
        changes={"from": from_status, "to": to_status, "effective_date": str(effective_date)},
    )
    return student


@transaction.atomic
def unlink_guardian(*, request, link):
    student, guardian_id = link.student, link.guardian_id
    link.delete()
    audit.record("guardian_unlinked", request=request, target=student, changes={"guardian_id": guardian_id})
