"""
Student statuses and the allowed changes between them. Edit here to change the rules.

Status changes always need a reason and are kept as history (StudentStatusChange).
"""

from django.db import models
from django.utils.translation import gettext_lazy as _


class StudentStatus(models.TextChoices):
    ACTIVE = "active", _("Studying")
    LEFT = "left", _("Left the institute")
    ALUMNI = "alumni", _("Completed the course")
    ENTERED_IN_ERROR = "entered_in_error", _("Added by mistake")


# from status -> statuses it may change to
ALLOWED_CHANGES = {
    StudentStatus.ACTIVE: {StudentStatus.LEFT, StudentStatus.ALUMNI, StudentStatus.ENTERED_IN_ERROR},
    StudentStatus.LEFT: {StudentStatus.ACTIVE, StudentStatus.ENTERED_IN_ERROR},  # left -> active = re-admission
    StudentStatus.ALUMNI: {StudentStatus.ENTERED_IN_ERROR},
    StudentStatus.ENTERED_IN_ERROR: set(),  # final
}

# Statuses a student can be created or imported with.
INITIAL_STATUSES = [StudentStatus.ACTIVE, StudentStatus.LEFT, StudentStatus.ALUMNI]


def allowed_next(status):
    return ALLOWED_CHANGES.get(StudentStatus(status), set())


def can_change(from_status, to_status):
    return StudentStatus(to_status) in allowed_next(from_status)
