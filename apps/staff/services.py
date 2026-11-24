"""Staff records: every change goes through here (history row + activity log)."""

from django.db import transaction
from django.utils.translation import gettext as _

from apps.core import audit

from .models import StaffChange, StaffMember, StaffStatus


class NotAllowed(Exception):
    pass


@transaction.atomic
def create_staff(*, request, data, actor=None):
    staff = StaffMember.objects.create(**data)
    StaffChange.objects.create(staff=staff, kind=StaffChange.Kind.JOINED, effective_date=staff.joining_date,
                               details={"department": str(staff.department or ""), "designation": str(staff.designation or ""),
                                        "job_kind": staff.job_kind},
                               changed_by=request.user if request else actor)
    from . import leave

    leave.give_joining_share(staff=staff, actor=request.user if request else actor)
    if request is not None:
        audit.record("staff_added", request=request, target=staff)
    return staff


def record_update(request, staff, changed_fields):
    """Which fields changed (never the old or new values: staff details are personal data)."""
    if changed_fields:
        audit.record("staff_changed", request=request, target=staff, changes={"fields": list(changed_fields)})


@transaction.atomic
def change_job(*, request, staff, department, designation, job_kind, effective_date, reason):
    if not staff.is_working:
        raise NotAllowed(_("This person has left the institute."))
    details = {}
    for field, new in (("department", department), ("designation", designation), ("job_kind", job_kind)):
        old = getattr(staff, field)
        if old != new:
            details[field] = [str(old or "—") if field != "job_kind" else old, str(new or "—") if field != "job_kind" else new]
            setattr(staff, field, new)
    if not details:
        raise NotAllowed(_("Nothing was changed."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    staff.save()
    StaffChange.objects.create(staff=staff, kind=StaffChange.Kind.JOB, effective_date=effective_date, details=details,
                               reason=reason, changed_by=request.user)
    audit.record("staff_job_changed", request=request, target=staff, changes={"fields": list(details), "date": str(effective_date)})


@transaction.atomic
def mark_left(*, request, staff, left_on, reason):
    if not staff.is_working:
        raise NotAllowed(_("This person has already left the institute."))
    if left_on < staff.joining_date:
        raise NotAllowed(_("The date left cannot be before the joining date (%(d)s).") % {"d": staff.joining_date.strftime("%d-%m-%Y")})
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    staff.status, staff.left_on, staff.left_reason = StaffStatus.LEFT, left_on, reason
    staff.save(update_fields=["status", "left_on", "left_reason", "updated_at"])
    StaffChange.objects.create(staff=staff, kind=StaffChange.Kind.LEFT, effective_date=left_on, reason=reason,
                               changed_by=request.user)
    audit.record("staff_left", request=request, target=staff, changes={"date": str(left_on)})


@transaction.atomic
def rejoin(*, request, staff, joining_date, reason):
    if staff.is_working:
        raise NotAllowed(_("This person is already working here."))
    if staff.left_on and joining_date <= staff.left_on:
        raise NotAllowed(_("The new joining date must be after the date they left (%(d)s).") % {"d": staff.left_on.strftime("%d-%m-%Y")})
    staff.status, staff.joining_date, staff.left_on, staff.left_reason = StaffStatus.WORKING, joining_date, None, ""
    staff.save(update_fields=["status", "joining_date", "left_on", "left_reason", "updated_at"])
    StaffChange.objects.create(staff=staff, kind=StaffChange.Kind.REJOINED, effective_date=joining_date, reason=reason,
                               changed_by=request.user)
    from . import leave

    leave.give_joining_share(staff=staff, actor=request.user)
    audit.record("staff_rejoined", request=request, target=staff, changes={"date": str(joining_date)})
