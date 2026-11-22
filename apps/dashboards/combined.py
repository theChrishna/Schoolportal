"""
The chairman's combined, read-only view of all institutes in their group(s) (`combined.view`).

How it stays safe:
1. Which institutes: only the active institutes of the groups where this person holds a group-wide
   role with `combined.view` (access.groups_with_perm). Nothing is taken from the address bar.
2. How: one institute at a time, inside tenant_scope(institute), with the SAME figure functions as
   that institute's own dashboard. It never uses the unfiltered `unscoped` managers, so a figure can
   only ever contain rows of the institute being worked out.
3. Read-only: everything is worked out inside a PostgreSQL READ ONLY transaction, so even a mistake
   in the code cannot save anything. The result is plain numbers (no model objects) handed to the page.
"""

from contextlib import contextmanager
from decimal import Decimal

from django.db import connection, transaction
from django.utils import timezone

from apps.academics.models import AcademicYear
from apps.core import access
from apps.core.models import Institute
from apps.core.roles import Perm
from apps.core.tenancy import tenant_scope

from . import figures

ZERO = Decimal(0)
TOTALS = ("today", "month", "year_total", "owed", "overdue", "overdue_students", "studying", "pay_back_students",
          "pay_back_amount")


def allowed_institutes(user):
    groups = access.groups_with_perm(user, Perm.COMBINED_VIEW)
    return list(Institute.objects.filter(group__in=groups, is_active=True).select_related("group")
                .order_by("group__name", "name"))


@contextmanager
def read_only():
    """
    Nothing done inside can be saved.
    - Normally (a page request is not inside a transaction): a READ ONLY database transaction, in which
      any INSERT, UPDATE or DELETE fails at once.
    - If called inside another transaction (tests, scripts), READ ONLY would change that outer
      transaction too, so a savepoint is used instead and always rolled back.
    """
    if not connection.in_atomic_block:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            yield
        return
    with transaction.atomic():
        try:
            yield
        finally:
            transaction.set_rollback(True)


def institute_row(institute, today):
    """The figures of one institute, as plain numbers. Runs inside tenant_scope(institute)."""
    with tenant_scope(institute):
        year = AcademicYear.objects.filter(is_current=True).first()
        day = figures.Period("today", today, today, "", year)
        month = figures.Period("month", today.replace(day=1), today, "", year)
        row = {"institute_id": institute.pk, "name": institute.name, "group": institute.group.name,
               "year": year.name if year else "", "today": figures.collected(day)["net"],
               "month": figures.collected(month)["net"], "year_total": ZERO}
        if year and year.dates_set:
            row["year_total"] = figures.collected(figures.Period("year", year.start_date, year.end_date, "", year))["net"]
        owed = figures.fees_owed(year, today) if year else None
        row.update(owed=owed["owed"] if owed else ZERO, overdue=owed["overdue"] if owed else ZERO,
                   overdue_students=owed["overdue_students"] if owed else 0)
        studying = figures.students(year) if year else None
        row["studying"] = studying["studying"] if studying else 0
        sc = figures.scholarships(year, full=False)
        row.update(pay_back_students=sc["must_pay_back_students"], pay_back_amount=sc["must_pay_back_amount"])
    return row


def combined(user, today=None):
    """{"rows": [...], "total": {...}} for every institute this person may see together. Read-only."""
    today = today or timezone.localdate()
    institutes = allowed_institutes(user)
    with read_only():
        rows = [institute_row(i, today) for i in institutes]
    total = {k: sum((r[k] for r in rows), 0) for k in TOTALS}
    return {"rows": rows, "total": total, "groups": sorted({r["group"] for r in rows})}
