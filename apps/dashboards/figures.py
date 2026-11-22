"""
Dashboard figures for ONE institute (the current one). Everything is read and worked out each time
from the records: charges and payments (through apps/fees/accounts.py, the same rule as the Fees tab
and the fees due list), the money book (ledger), enrolments, documents and scholarships.
Nothing here writes, and nothing keeps its own totals.
"""

import calendar
import datetime
from collections import OrderedDict
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.academics.models import AcademicYear, Enrolment
from apps.fees import accounts
from apps.fees.models import Concession
from apps.finance import cash
from apps.finance.models import LedgerEntry, MoneyAccount, Payment, Refund
from apps.students.models import Student, StudentStatusChange
from apps.students.status import StudentStatus

ZERO = Decimal(0)


# --- Periods ---------------------------------------------------------------------------------------------------


class Period:
    """Today, this month, one month of the academic year, or the academic year."""

    def __init__(self, kind, start, end, label, year):
        self.kind, self.start, self.end, self.label, self.year = kind, start, end, label, year


def months_of(year):
    if not (year and year.dates_set):
        return []
    out, day = [], year.start_date.replace(day=1)
    while day <= year.end_date:
        out.append(day)
        day = (day + datetime.timedelta(days=32)).replace(day=1)
    return out


def period_from(params, today=None):
    """?period=today|month|year, ?month=YYYY-MM, ?year=<id>. Unknown values fall back to today."""
    today = today or timezone.localdate()
    year = None
    if str(params.get("year", "")).isdigit():
        year = AcademicYear.objects.filter(pk=params["year"]).first()
    year = year or AcademicYear.objects.filter(is_current=True).first()
    kind = params.get("period", "today")
    if kind == "month":
        try:
            first = datetime.datetime.strptime(params.get("month") or today.strftime("%Y-%m"), "%Y-%m").date()
        except ValueError:
            first = today.replace(day=1)
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        return Period("month", first, last, first.strftime("%m-%Y"), year)
    if kind == "year" and year and year.dates_set:
        return Period("year", year.start_date, year.end_date, year.name, year)
    return Period("today", today, today, today.strftime("%d-%m-%Y"), year)


def bars(rows):
    """[(label, value, link)] -> [{"label", "value", "width", "link"}] with widths in % of the largest."""
    rows = list(rows)
    top = max((abs(v) for _l, v, _k in rows), default=0) or 1
    return [{"label": label, "value": value, "width": max(2, int(abs(value) * 100 / top)) if value else 0, "link": link}
            for label, value, link in rows]


def class_of(year):
    """{student id: (position, class name, class id)} from the year's class records."""
    if year is None:
        return {}
    return {r["student_id"]: (r["school_class__position"], r["school_class__name"], r["school_class_id"]) for r in
            Enrolment.objects.filter(year=year, ended_at__isnull=True)
            .values("student_id", "school_class__position", "school_class__name", "school_class_id")}


def _by_class(amounts, classes):
    """{student id: amount} -> [(position, name, class id, total)] sorted by class."""
    totals = {}
    for sid, amount in amounts.items():
        if not amount:
            continue
        pos, name, cid = classes.get(sid, (9999, _("No class yet"), None))
        key = (pos, name, cid)
        totals[key] = totals.get(key, ZERO) + amount
    return [(pos, name, cid, total) for (pos, name, cid), total in sorted(totals.items(), key=lambda kv: (kv[0][0], kv[0][1]))]


# --- Money -------------------------------------------------------------------------------------------------------


def collected(period, collector=None):
    payments = Payment.objects.filter(received_on__range=(period.start, period.end)).exclude(status=Payment.Status.CANCELLED)
    if collector is not None:
        payments = payments.filter(collected_by=collector)
    kinds = dict(Payment.Kind.choices)
    by_kind = [(kinds[r["kind"]], r["n"], r["t"]) for r in
               payments.values("kind").annotate(t=Sum("amount"), n=Count("id")).order_by("kind")]
    received = sum((t for _k, _n, t in by_kind), ZERO)
    entries = LedgerEntry.objects.filter(entry_date__range=(period.start, period.end))
    if collector is not None:
        entries = entries.filter(created_by=collector)
    bounced = -(entries.filter(kind=LedgerEntry.Kind.CHEQUE_BOUNCED).aggregate(t=Sum("amount"))["t"] or ZERO)
    refunds = -(entries.filter(kind=LedgerEntry.Kind.REFUND).aggregate(t=Sum("amount"))["t"] or ZERO)
    return {"by_kind": by_kind, "received": received, "bounced": bounced, "refunds": refunds,
            "net": received - bounced - refunds, "payments": payments}


def fees_owed(year, today=None):
    today = today or timezone.localdate()
    if year is None:
        return None
    balances = accounts.student_balances(year, today=today)
    owed = sum((b["owed"] for b in balances.values()), ZERO)
    due = sum((b["due"] for b in balances.values()), ZERO)
    overdue = sum((b["overdue"] for b in balances.values()), ZERO)
    return {"owed": owed, "due_now": due, "not_yet_due": owed - due, "overdue": overdue,
            "overdue_students": sum(1 for b in balances.values() if b["overdue"] > 0),
            "extra": sum((b["extra"] for b in balances.values()), ZERO), "balances": balances}


def money(period, today=None):
    today = today or timezone.localdate()
    year = period.year
    got = collected(period)
    owed = fees_owed(year, today)
    classes = class_of(year)
    paid_by_student = {r["student_id"]: r["t"] for r in got["payments"].values("student_id").annotate(t=Sum("amount")).order_by()}
    yesterday = today - datetime.timedelta(days=1)
    collected_by_class = bars((name, total, None) for _p, name, _c, total in _by_class(paid_by_student, classes))
    owed_by_class = []
    if owed:
        owed_by_class = bars((name, total, {"class": cid} if cid else None)
                             for _p, name, cid, total in _by_class({s: b["owed"] for s, b in owed["balances"].items()}, classes))
    cash_now = cash.today_summary(today)
    return {
        "collected": got, "owed": owed, "collected_by_class": collected_by_class, "owed_by_class": owed_by_class,
        "yesterday": yesterday, "cash": cash_now,
        "concessions_waiting": Concession.objects.filter(status=Concession.Status.ASKED).count(),
        "refunds_waiting": Refund.objects.filter(status=Refund.Status.ASKED).count(),
    }


def my_collections(user, today=None):
    """The cashier's own figures only."""
    today = today or timezone.localdate()
    day = Period("today", today, today, "", None)
    month = Period("month", today.replace(day=1), today, "", None)
    held = cash.not_handed_over(user)
    return {"today": collected(day, collector=user), "month": collected(month, collector=user),
            "not_handed_over": held["expected"]}


# --- Students and documents ---------------------------------------------------------------------------------------


def students(year, request=None):
    if year is None:
        return None
    rows = (Enrolment.objects.filter(year=year, ended_at__isnull=True, student__status=StudentStatus.ACTIVE)
            .values("school_class_id", "school_class__name", "school_class__position", "section__name")
            .annotate(n=Count("student", distinct=True)).order_by("school_class__position", "school_class__name", "section__name"))
    per_class = OrderedDict()
    for r in rows:
        c = per_class.setdefault(r["school_class_id"], {"name": r["school_class__name"], "n": 0, "sections": []})
        c["n"] += r["n"]
        c["sections"].append((r["section__name"] or _("no section"), r["n"]))
    studying_ids = set(Enrolment.objects.filter(year=year, ended_at__isnull=True, student__status=StudentStatus.ACTIVE)
                       .values_list("student_id", flat=True))
    within = Q(effective_date__range=(year.start_date, year.end_date)) if year.dates_set else Q(pk__in=[])
    changes = dict(StudentStatusChange.objects.filter(within).values("to_status").annotate(n=Count("student", distinct=True))
                   .values_list("to_status", "n"))
    out = {
        "studying": len(studying_ids),
        "by_class": bars((c["name"], c["n"], {"class": cid}) for cid, c in per_class.items()),
        "sections": per_class,
        "admitted": (Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR)
                     .filter(admission_date__range=(year.start_date, year.end_date)).count() if year.dates_set else 0),
        "left": changes.get(StudentStatus.LEFT, 0), "completed": changes.get(StudentStatus.ALUMNI, 0),
        "no_class": (Student.objects.filter(status=StudentStatus.ACTIVE)
                     .exclude(enrolments__year=year, enrolments__ended_at__isnull=True).count()),
        "documents": documents(studying_ids, request) if request is not None else None,
    }
    return out


def documents(studying_ids, request):
    """Must-have documents still missing (kinds this person may see), and documents waiting to be checked."""
    from apps.core.roles import Perm
    from apps.documents.access import request_categories
    from apps.documents.models import DocumentType, StudentDocument, VersionStatus

    if not request.tenant.can(Perm.DOCUMENTS_VIEW):
        return None
    categories = request_categories(request, Perm.DOCUMENTS_VIEW)
    required = list(DocumentType.objects.filter(is_active=True, is_required=True, category__in=categories))
    have = set(StudentDocument.objects.filter(
        student_id__in=studying_ids, document_type__in=required,
        current_version__status__in=[VersionStatus.UPLOADED, VersionStatus.VERIFIED]).values_list("student_id", "document_type_id"))
    missing_by_type = bars((t.name, sum(1 for s in studying_ids if (s, t.pk) not in have), None) for t in required)
    students_missing = sum(1 for s in studying_ids if any((s, t.pk) not in have for t in required))
    waiting = StudentDocument.objects.filter(document_type__category__in=categories,
                                             current_version__status=VersionStatus.UPLOADED).count()
    return {"students_missing": students_missing, "by_type": missing_by_type, "waiting": waiting}


# --- Scholarships -------------------------------------------------------------------------------------------------


def scholarships(year, full=True):
    from apps.scholarships.models import Application, ExamCondition, Payment as ScholarshipPayment, Repayment
    from apps.scholarships.status import ApplicationStatus, ConditionStatus

    out = {}
    due = ExamCondition.objects.filter(status=ConditionStatus.REPAYMENT_DUE)
    amount_due = due.aggregate(t=Sum("amount_due"))["t"] or ZERO
    repaid = Repayment.objects.filter(condition__in=due).aggregate(
        p=Sum("amount", filter=Q(kind=Repayment.Kind.REPAYMENT)), r=Sum("amount", filter=Q(kind=Repayment.Kind.REVERSAL)))
    out["must_pay_back_students"] = due.values("application__student").distinct().count()
    out["must_pay_back_amount"] = amount_due - (repaid["p"] or ZERO) + (repaid["r"] or ZERO)
    out["paid_back"] = ExamCondition.objects.filter(status=ConditionStatus.REPAID).count()
    if not full or year is None:
        return out
    labels = dict(ApplicationStatus.choices)
    counts = dict(Application.objects.filter(academic_year=year).values("status").annotate(n=Count("id")).values_list("status", "n"))
    out["by_status"] = bars((labels[s], counts.get(s, 0), {"status": s}) for s in ApplicationStatus.values
                            if s != ApplicationStatus.CANCELLED or counts.get(s))
    paid = ScholarshipPayment.objects.filter(application__academic_year=year).aggregate(
        p=Sum("amount", filter=Q(kind=ScholarshipPayment.Kind.PAYMENT)),
        r=Sum("amount", filter=Q(kind=ScholarshipPayment.Kind.REVERSAL)))
    out["paid_out"] = (paid["p"] or ZERO) - (paid["r"] or ZERO)
    clabels = dict(ConditionStatus.choices)
    ccounts = dict(ExamCondition.objects.filter(application__academic_year=year).values("status")
                   .annotate(n=Count("id")).values_list("status", "n"))
    out["conditions"] = [(clabels[s], ccounts.get(s, 0)) for s in
                         (ConditionStatus.EXAM_PENDING, ConditionStatus.APPEARED, ConditionStatus.ABSENT)]
    return out


def balances():
    from apps.finance.services import balance

    return [(a, balance(a)) for a in MoneyAccount.objects.filter(is_active=True)]
