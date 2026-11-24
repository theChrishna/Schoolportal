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
    CASHIER = "cashier", _("Cashier")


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
    Role.CASHIER: Scope.INSTITUTE,
}

INSTITUTE_ROLES = [role for role, scope in ROLE_SCOPE.items() if scope == Scope.INSTITUTE]


class Perm:
    """Permission names. Add new ones here, then give them to roles below."""

    # Core
    INSTITUTE_VIEW = "institute.view"
    ACCESS_VIEW = "access.view"  # see the Access management page
    ACCESS_MANAGE = "access.manage"  # grant and remove roles
    AUDIT_VIEW = "audit.view"
    COMBINED_VIEW = "combined.view"  # read-only "All institutes" dashboard (apps/dashboards/combined.py)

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
    FEES_VIEW = "fees.view"  # a student's fees (Fees tab, the collect page)
    FEES_DUE_LIST = "fees.due_list"  # fees due list and concessions list (not for the cashier)
    FEES_COLLECT_BANK = "fees.collect_bank"  # record a bank transfer or UPI to the bank account
    FEES_RECEIPT_CANCEL = "fees.receipt_cancel"
    FEES_REFUND_ASK = "fees.refund_ask"  # ask for a refund (approved with fees.approve), then record it paid
    FEES_MOVE_PAID = "fees.move_paid"  # use money paid more than owed for other instalments
    FEES_COLLECT = "fees.collect"
    FEES_CONCESSION_ASK = "fees.concession_ask"  # ask for a concession (approved by fees.approve)
    # Record a fee agreed at admission, lower or higher than the standard fee (apps/fees/agreements.py).
    # Within the limit (AgreedFeeRule) it takes effect at once; above it, or any higher fee, another person with
    # fees.approve decides. Draft: head, chairman and accountant (docs/TODO.md, questions for the chairman).
    FEES_AGREE = "fees.agree"
    FEES_APPROVE = "fees.approve"  # approve concessions, confirm late fines, cancel or add instalments, refunds
    FEES_SETUP = "fees.setup"  # Data tools: fee heads, instalment plans, fee structure, creating charges

    # Finance (money accounts, ledger, collections, cash close)
    FINANCE_SETUP = "finance.setup"  # Data tools: money accounts, details printed on receipts
    FINANCE_COLLECTIONS_ALL = "finance.collections_all"  # everyone's collections (without it: only your own)
    FINANCE_CHEQUES = "finance.cheques"  # mark cheques/DDs cleared or bounced
    FINANCE_CASH_CLOSE_SUBMIT = "finance.cash_close_submit"
    FINANCE_CASH_CLOSE_VERIFY = "finance.cash_close_verify"  # count, record the difference, mark deposited
    FINANCE_TODAY = "finance.today"  # "Today's money" page

    # Dashboards (money: finance.today; scholarships: scholarships.view)
    DASHBOARD_STUDENTS = "dashboard.students"  # student and document figures

    # Scholarships
    SCHOLARSHIPS_VIEW = "scholarships.view"
    SCHOLARSHIPS_EDIT = "scholarships.edit"
    SCHOLARSHIPS_CONFIRM_REPAYMENT_DUE = "scholarships.confirm_repayment_due"
    SCHOLARSHIPS_MARK_REPAID = "scholarships.mark_repaid"
    SCHOLARSHIPS_RECORD_PAYOUT = "scholarships.record_payout"  # record that money was paid out
    SCHOLARSHIPS_IMPORT = "scholarships.import"  # Data tools: scholarship list from a file

    # Staff and payroll
    STAFF_VIEW = "staff.view"
    STAFF_EDIT = "staff.edit"  # add or change staff, job changes, left / joined again
    STAFF_ATTENDANCE = "staff.attendance"  # mark and change staff attendance
    STAFF_LEAVE_ENTER = "staff.leave_enter"  # add and cancel leave
    STAFF_LEAVE_APPROVE = "staff.leave_approve"
    STAFF_LISTS = "staff.lists"  # Data tools: departments, designations, holidays (HR too)
    STAFF_SETUP = "staff.setup"  # Data tools: working days, kinds of leave, leave year, opening balances
    STAFF_IMPORT = "staff.import"  # Data tools: add many staff from a file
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
    Perm.STUDENTS_PROMOTE, Perm.ACADEMICS_SETUP, Perm.FEES_SETUP, Perm.FINANCE_SETUP,
    Perm.STAFF_SETUP, Perm.STAFF_IMPORT,
})

ROLE_PERMISSIONS = {
    # Configures and maintains the platform. No student, fee or salary data, except in full access mode
    # (PLATFORM_ADMIN_FULL_ACCESS, apps/core/access.py; draft, changed by choice).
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
        Perm.FEES_AGREE,
        Perm.FEES_DUE_LIST,
        Perm.FEES_COLLECT_BANK,
        Perm.FEES_RECEIPT_CANCEL,
        Perm.FEES_REFUND_ASK,
        Perm.FEES_MOVE_PAID,
        Perm.FINANCE_COLLECTIONS_ALL,
        Perm.FINANCE_CHEQUES,
        Perm.FINANCE_CASH_CLOSE_SUBMIT,
        Perm.FINANCE_CASH_CLOSE_VERIFY,
        Perm.FINANCE_TODAY,
        Perm.SCHOLARSHIPS_VIEW,
        Perm.SCHOLARSHIPS_RECORD_PAYOUT,
        Perm.SCHOLARSHIPS_MARK_REPAID,
    }),
    Role.HR: frozenset({
        Perm.INSTITUTE_VIEW,
        Perm.STAFF_VIEW,
        Perm.STAFF_EDIT,
        Perm.STAFF_ATTENDANCE,
        Perm.STAFF_LEAVE_ENTER,
        Perm.STAFF_LISTS,
        Perm.PAYROLL_VIEW,
        Perm.PAYROLL_RUN,
    }),
    # Collects cash, cheques and DDs at the counter and prints receipts. Sees only their own
    # collections. Cannot cancel receipts, record bank payments, or see the fees due list.
    Role.CASHIER: frozenset({
        Perm.INSTITUTE_VIEW,
        Perm.STUDENTS_VIEW,
        Perm.FEES_VIEW,
        Perm.FEES_COLLECT,
        Perm.FINANCE_CASH_CLOSE_SUBMIT,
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
        Perm.DASHBOARD_STUDENTS,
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
