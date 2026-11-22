"""
Scholarship statuses and the allowed changes. Edit here to change the rules.

Statuses only move forward. Every change is kept as a StatusEntry (who, when, why).
A mistake is fixed with a correction entry that goes back one step; money records
are corrected by reversal entries, which move the status back automatically.
The screens use the plain words below; the codes are for the program only.
"""

from django.db import models
from django.utils.translation import gettext_lazy as _


class ApplicationStatus(models.TextChoices):
    APPLIED = "applied", _("Applied")
    UNDER_REVIEW = "under_review", _("Being checked")
    APPROVED = "approved", _("Approved")
    REJECTED = "rejected", _("Not approved")
    PAID = "paid", _("Money paid")
    CANCELLED = "cancelled", _("Cancelled")


# Changes a person makes with a button. "Money paid" is never a button: it happens
# when the first payment record is saved.
MANUAL_CHANGES = {
    ApplicationStatus.APPLIED: {ApplicationStatus.UNDER_REVIEW, ApplicationStatus.REJECTED, ApplicationStatus.CANCELLED},
    ApplicationStatus.UNDER_REVIEW: {ApplicationStatus.APPROVED, ApplicationStatus.REJECTED, ApplicationStatus.CANCELLED},
    ApplicationStatus.APPROVED: {ApplicationStatus.CANCELLED},
}

# A reason must be written for these changes.
REASON_REQUIRED = {ApplicationStatus.REJECTED, ApplicationStatus.CANCELLED}

# Payments can be recorded only in these statuses (more than one payment is allowed).
PAYMENT_ALLOWED = {ApplicationStatus.APPROVED, ApplicationStatus.PAID}

# A scholarship counts as active (e.g. the student can't be marked "Added by mistake").
INACTIVE = {ApplicationStatus.REJECTED, ApplicationStatus.CANCELLED}

# Order used for "moving forward" checks (e.g. in the list upload).
ORDER = [
    ApplicationStatus.APPLIED,
    ApplicationStatus.UNDER_REVIEW,
    ApplicationStatus.APPROVED,
    ApplicationStatus.PAID,
]


def manual_next(status):
    return MANUAL_CHANGES.get(ApplicationStatus(status), set())


def is_forward(from_status, to_status):
    """True if `to_status` is later on the main path than `from_status`."""
    if from_status not in ORDER or to_status not in ORDER:
        return False
    return ORDER.index(to_status) > ORDER.index(from_status)


class ConditionStatus(models.TextChoices):
    """The exam condition of a paid scholarship (one per exam the student must sit)."""

    EXAM_PENDING = "exam_pending", _("Exam not yet taken")
    APPEARED = "appeared", _("Took the exam")
    ABSENT = "absent", _("Absent from exam")
    EXCUSED = "excused", _("Excused")
    REPAYMENT_DUE = "repayment_due", _("Must pay back")
    REPAID = "repaid", _("Paid back")


# Set from the exam attendance (never by hand): exam_pending -> appeared / absent.
# A person confirms absent -> repayment_due (chairman or head, one student at a time).
# repayment_due -> repaid happens when the paying-back records cover the amount due.
# "Excused" is only possible when the scheme allows it (switched off for now).
PAST_ABSENT = {ConditionStatus.REPAYMENT_DUE, ConditionStatus.REPAID, ConditionStatus.EXCUSED}
