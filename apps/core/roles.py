"""
Roles and permissions: the one file to edit.

Roles are built in (custom roles may come later). Each role works at one scope:
  - system:    the whole platform (platform admin only)
  - group:     every institute in one group (chairman)
  - institute: one institute (everyone else)

To change what a role can do, edit ROLE_PERMISSIONS below. Permission names are
plain strings "<module>.<action>". Modules check them when they are built.
"""

from django.db import models
from django.utils.translation import gettext_lazy as _


class Role(models.TextChoices):
    PLATFORM_ADMIN = "platform_admin", _("System administrator")
    CHAIRMAN = "chairman", _("Chairman")
    INSTITUTE_HEAD = "institute_head", _("Head of institute")
    ACCOUNTANT = "accountant", _("Accountant")
    HR = "hr", _("Staff office (HR)")
    REGISTRAR = "registrar", _("Registrar")


class Scope(models.TextChoices):
    SYSTEM = "system", _("The whole system")
    GROUP = "group", _("All institutes in the group")
    INSTITUTE = "institute", _("One institute")


ROLE_SCOPE = {
    Role.PLATFORM_ADMIN: Scope.SYSTEM,
    Role.CHAIRMAN: Scope.GROUP,
    Role.INSTITUTE_HEAD: Scope.INSTITUTE,
    Role.ACCOUNTANT: Scope.INSTITUTE,
    Role.HR: Scope.INSTITUTE,
    Role.REGISTRAR: Scope.INSTITUTE,
}

INSTITUTE_ROLES = [role for role, scope in ROLE_SCOPE.items() if scope == Scope.INSTITUTE]


class Perm:
    """Permission names. Add new ones here, then give them to roles below."""

    # Core
    INSTITUTE_VIEW = "institute.view"
    ACCESS_VIEW = "access.view"  # see the Access management page
    ACCESS_MANAGE = "access.manage"  # grant and remove roles
    AUDIT_VIEW = "audit.view"
    COMBINED_VIEW = "combined.view"  # read-only view across all institutes (step 11)

    # Students and documents
    STUDENTS_VIEW = "students.view"
    STUDENTS_EDIT = "students.edit"
    STUDENTS_IMPORT = "students.import"  # Data tools: add many students from a file
    STUDENTS_PROMOTE = "students.promote"  # Data tools: move students to the next year
    ACADEMICS_SETUP = "academics.setup"  # Data tools: academic years, classes, sections
    DOCUMENTS_VIEW = "documents.view"
    DOCUMENTS_UPLOAD = "documents.upload"  # see DOCUMENT_CATEGORY_LIMITS
    DOCUMENTS_VERIFY = "documents.verify"
    DOCUMENTS_TYPES = "documents.types"  # manage the institute's document types
    DOCUMENTS_BULK_UPLOAD = "documents.bulk_upload"  # Data tools: many scanned documents at once

    # Exams
    EXAMS_VIEW = "exams.view"
    EXAMS_EDIT = "exams.edit"

    # Fees
    FEES_VIEW = "fees.view"
    FEES_COLLECT = "fees.collect"
    FEES_CONCESSION_ASK = "fees.concession_ask"  # ask for a concession (approved by fees.approve)
    FEES_APPROVE = "fees.approve"  # approve concessions, confirm late fines, cancel or add instalments, refunds
    FEES_SETUP = "fees.setup"  # Data tools: fee heads, instalment plans, fee structure, creating charges

    # Scholarships
    SCHOLARSHIPS_VIEW = "scholarships.view"
    SCHOLARSHIPS_EDIT = "scholarships.edit"
    SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE = "scholarships.confirm_repayment_due"
    SCHOLARSHIPS_MARK_REPAID = "scholarships.mark_repaid"
    SCHOLARSHIPS_RECORD_PAYOUT = "scholarships.record_payout"  # record that money was paid out
    SCHOLARSHIPS_IMPORT = "scholarships.import"  # Data tools: scholarship list from a file

    # Staff and payroll
    STAFF_VIEW = "staff.view"
    STAFF_EDIT = "staff.edit"
    PAYROLL_VIEW = "payroll.view"
    PAYROLL_RUN = "payroll.run"
    PAYROLL_APPROVE = "payroll.approve"


ALL_PERMISSIONS = frozenset(
    value for name, value in vars(Perm).items() if name.isupper() and isinstance(value, str)
)

_INSTITUTE_DATA = ALL_PERMISSIONS - {Perm.ACCESS_VIEW, Perm.ACCESS_MANAGE, Perm.COMBINED_VIEW}

# Data tools (imports and bulk uploads) are for one administrator or helper, not for
# everyone. Chairman and head have them through _INSTITUTE_DATA; no other role does.
DATA_TOOL_PERMISSIONS = frozenset({
    Perm.STUDENTS_IMPORT, Perm.DOCUMENTS_BULK_UPLOAD, Perm.SCHOLARSHIPS_IMPORT,
    Perm.STUDENTS_PROMOTE, Perm.ACADEMICS_SETUP, Perm.FEES_SETUP,
})

ROLE_PERMISSIONS = {
    # Configures and maintains the platform. No student, fee or salary data.
    Role.PLATFORM_ADMIN: frozenset({
        Perm.ACCESS_VIEW,
        Perm.ACCESS_MANAGE,
        Perm.AUDIT_VIEW,
    }),
    # Everything in every institute of the group, plus the combined view.
    # Can view the Access page but not change it.
    Role.CHAIRMAN: _INSTITUTE_DATA | {Perm.ACCESS_VIEW, Perm.COMBINED_VIEW},
    # Runs one institute.
    Role.INSTITUTE_HEAD: _INSTITUTE_DATA,
    Role.ACCOUNTANT: frozenset({
        Perm.INSTITUTE_VIEW,
        Perm.STUDENTS_VIEW,
        Perm.DOCUMENTS_VIEW,  # fee and scholarship documents only (DOCUMENT_CATEGORY_LIMITS)
        Perm.DOCUMENTS_UPLOAD,  # fee and scholarship documents only
        Perm.FEES_VIEW,
        Perm.FEES_COLLECT,
        Perm.FEES_CONCESSION_ASK,
        Perm.SCHOLARSHIPS_VIEW,
        Perm.SCHOLARSHIPS_RECORD_PAYOUT,
        Perm.SCHOLARSHIPS_MARK_REPAID,
    }),
    Role.HR: frozenset({
        Perm.INSTITUTE_VIEW,
        Perm.STAFF_VIEW,
        Perm.STAFF_EDIT,
        Perm.PAYROLL_VIEW,
        Perm.PAYROLL_RUN,
    }),
    Role.REGISTRAR: frozenset({
        Perm.INSTITUTE_VIEW,
        Perm.STUDENTS_VIEW,
        Perm.STUDENTS_EDIT,
        Perm.DOCUMENTS_VIEW,  # all categories except scholarships (DOCUMENT_CATEGORY_LIMITS)
        Perm.DOCUMENTS_UPLOAD,
        Perm.DOCUMENTS_VERIFY,
        Perm.EXAMS_VIEW,
        Perm.EXAMS_EDIT,
    }),
}

# Document categories. Every document type belongs to one of these.
DOCUMENT_CATEGORIES = {
    "admission": _("Admission"),
    "identity": _("Identity"),
    "academic": _("Studies"),
    "fees": _("Fees"),
    "scholarships": _("Scholarships"),
    "other": _("Other"),
}

# Roles that may only see, upload and verify documents in some categories.
# Roles not listed here have no category limit. Applies to documents.view,
# documents.upload and documents.verify alike (apps/documents/access.py).
DOCUMENT_CATEGORY_LIMITS = {
    Role.ACCOUNTANT: frozenset({"fees", "scholarships"}),
    # Scholarship information is visible only to chairman, head and accounts (docs/scholarships.md).
    Role.REGISTRAR: frozenset(DOCUMENT_CATEGORIES) - {"scholarships"},
}
