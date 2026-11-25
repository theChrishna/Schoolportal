import datetime

from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View

from apps.academics.models import AcademicYear
from apps.core import access
from apps.core.live import live_list
from apps.core.onboarding import basics_missing
from apps.finance.models import Payment
from apps.scholarships.models import Application
from apps.students.models import Student
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm, Role
from apps.core.templatetags.display import inr

from . import figures

PAGES = [
    ("dashboards:money", gettext_lazy("Money"), Perm.FINANCE_TODAY),
    ("dashboards:students", gettext_lazy("Students"), Perm.DASHBOARD_STUDENTS),
    ("dashboards:scholarships", gettext_lazy("Scholarships"), Perm.SCHOLARSHIPS_VIEW),
]


def pages_for(request):
    return [(name, label) for name, label, perm in PAGES if request.tenant.can(perm)]


def _context(request, current, period=None, **extra):
    years = AcademicYear.objects.order_by("-name")
    # live_wait: several quick changes of the period, month or year run the figures once (static/js/live.js).
    return {"pages": pages_for(request), "current": current, "period": period, "years": years,
            "months": figures.months_of(period.year) if period else [], "as_of": timezone.localtime(),
            "live_wait": 600, **extra}


def _page(request, template, body, ctx, *, nothing_yet=False):
    """
    A dashboard page, or for a live request (period, month or year changed) only its figures. Read-only.
    nothing_yet: there is nothing at all to count yet (no fee collected, no student, no scholarship): the page shows
    one box (templates/dashboards/_empty.html) instead of the period choice and a page of zeros.
    """
    found = _("Figures as of %(t)s") % {"t": timezone.localtime(ctx["as_of"]).strftime("%d-%m-%Y %H:%M")}
    return live_list(request, template, body, ctx, found=found, nothing_yet=nothing_yet)


class DashboardHomeView(InstitutePermissionRequiredMixin, View):
    """The "Dashboard" menu item: the first dashboard this person may see."""

    def get(self, request):
        pages = pages_for(request)
        if not pages:
            from apps.core.mixins import deny

            deny(request, "no dashboard")
        return redirect(pages[0][0])


class MoneyView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FINANCE_TODAY

    def get(self, request):
        period = figures.period_from(request.GET)
        data = figures.money(period)
        query = {"period": period.kind}
        if period.kind == "month":
            query["month"] = period.start.strftime("%Y-%m")
        collections_url = f"{reverse('finance:collections')}?" + (
            urlencode({"day": period.start.strftime("%d-%m-%Y")}) if period.kind == "today"
            else urlencode({"from": period.start.strftime("%d-%m-%Y"), "to": period.end.strftime("%d-%m-%Y")}))
        return _page(request, "dashboards/money.html", "dashboards/_money_body.html", _context(
            request, "dashboards:money", period, title=_("Money"), m=data, collections_url=collections_url,
            balances=figures.balances(), can_due_list=request.tenant.can(Perm.FEES_DUE_LIST),
            yesterday_text=data["yesterday"].strftime("%d-%m-%Y"),
            year_end_query=("&by=" + period.year.end_date.strftime("%d-%m-%Y")) if period.year and period.year.dates_set else ""),
            nothing_yet=not Payment.objects.exists())


class StudentsView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DASHBOARD_STUDENTS

    def get(self, request):
        period = figures.period_from({**request.GET.dict(), "period": "year"})
        return _page(request, "dashboards/students.html", "dashboards/_students_body.html", _context(
            request, "dashboards:students", period, title=_("Students"), s=figures.students(period.year, request), year_only=True,
            basics_missing=basics_missing()), nothing_yet=not Student.objects.exists())


class ScholarshipsView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.SCHOLARSHIPS_VIEW

    def get(self, request):
        period = figures.period_from({**request.GET.dict(), "period": "year"})
        full = request.tenant.can(Perm.SCHOLARSHIPS_EDIT)  # the accountant sees only "must pay back" and "paid back"
        return _page(request, "dashboards/scholarships.html", "dashboards/_scholarships_body.html", _context(
            request, "dashboards:scholarships", period, title=_("Scholarships"), sc=figures.scholarships(period.year, full=full), full=full,
            year_only=True), nothing_yet=not Application.objects.exists())


def staff_today(today):
    """Counts for today's staff attendance (present includes late and half day)."""
    from apps.staff import attendance

    sheet = attendance.day_sheet(today)
    c = sheet["counts"]
    return {"total": sheet["total"], "not_marked": sheet["not_marked"] if sheet["kind"] == "working" else 0,
            "present": c["present"] + c["late"] + c["half_day"], "absent": c["absent"], "on_leave": c["on_leave"]}


# --- "At a glance" on the home page -------------------------------------------------------------------------------


def _tile(label, value, url=None, money=True):
    return {"label": label, "value": inr(value) if money else value, "url": url}


def glance(request):
    """3 or 4 big numbers for the person's main role at this institute (home page)."""
    institute = request.tenant.institute
    if institute is None:
        return []
    roles = set(access.roles_at(request.user, institute))
    today = timezone.localdate()
    if roles & {Role.CHAIRMAN, Role.INSTITUTE_HEAD}:
        day = figures.period_from({"period": "today"})
        owed = figures.fees_owed(day.year, today)
        m = figures.collected(day)
        tiles = [_tile(_("Collected today"), m["net"], reverse("finance:collections"))]
        if owed:
            yesterday = (today - datetime.timedelta(days=1)).strftime("%d-%m-%Y")
            end = day.year.end_date.strftime("%d-%m-%Y") if day.year.dates_set else ""
            tiles += [_tile(_("Still to pay this year"), owed["owed"], reverse("fees:due") + "?" + urlencode({"by": end})),
                      _tile(_("Students with fees overdue"), owed["overdue_students"],
                            reverse("fees:due") + "?" + urlencode({"by": yesterday}), money=False)]
        from apps.fees.models import Concession
        from apps.finance.models import Refund

        from apps.fees.agreements import waiting_count as agreed_waiting

        waiting = (Concession.objects.filter(status=Concession.Status.ASKED).count()
                   + Refund.objects.filter(status=Refund.Status.ASKED).count() + agreed_waiting())
        tiles.append(_tile(_("Concessions, agreed fees and refunds waiting for approval"), waiting, reverse("fees:concessions"), money=False))
        staff = staff_today(today)
        if staff["total"]:
            tiles.append(_tile(_("Staff present today"), _("%(n)s of %(total)s") % {"n": staff["present"], "total": staff["total"]},
                               reverse("staff:attendance"), money=False))
        return tiles
    if Role.ACCOUNTANT in roles:
        day = figures.period_from({"period": "today"})
        from apps.finance import cash

        c = cash.today_summary(today)
        return [_tile(_("Collected today"), figures.collected(day)["net"], reverse("finance:collections")),
                _tile(_("Cash not yet handed over"), c["holding_total"], reverse("finance:today")),
                _tile(_("Cheques and DDs waiting to clear"), c["cheques_total"], reverse("finance:cheques")),
                _tile(_("Cash handovers to count"), c["submitted_n"], reverse("finance:cash_closes"), money=False)]
    if Role.CASHIER in roles:
        mine = figures.my_collections(request.user, today)
        return [_tile(_("My collections today"), mine["today"]["received"], reverse("finance:collections")),
                _tile(_("My collections this month"), mine["month"]["received"]),
                _tile(_("My cash not yet handed over"), mine["not_handed_over"], reverse("finance:hand_over"))]
    if Role.HR in roles:
        from django.db.models import Q

        from apps.staff.models import StaffMember, StaffStatus

        staff = staff_today(today)
        first = today.replace(day=1)
        moved = StaffMember.objects.filter(Q(joining_date__gte=first) | Q(left_on__gte=first)).count()
        return [_tile(_("Working staff"), StaffMember.objects.filter(status=StaffStatus.WORKING).count(),
                      reverse("staff:list"), money=False),
                _tile(_("Attendance today: not marked yet"), staff["not_marked"], reverse("staff:attendance"), money=False),
                _tile(_("Present today"), staff["present"], reverse("staff:attendance"), money=False),
                _tile(_("Absent or on leave today"), staff["absent"] + staff["on_leave"], reverse("staff:attendance"), money=False),
                _tile(_("Staff who joined or left this month"), moved, reverse("staff:list") + "?status=all", money=False)]
    if Role.REGISTRAR in roles:
        year = figures.period_from({"period": "year"}).year
        s = figures.students(year, request)
        if not s:
            return []
        tiles = [_tile(_("Studying students"), s["studying"], reverse("students:list"), money=False),
                 _tile(_("New admissions this year"), s["admitted"], money=False)]
        if s["documents"]:
            tiles += [_tile(_("Students with documents missing"), s["documents"]["students_missing"],
                            reverse("documents:missing"), money=False),
                      _tile(_("Documents waiting to be checked"), s["documents"]["waiting"], money=False)]
        return tiles
    return []


# --- The chairman's combined, read-only view of all institutes ----------------------------------------------------


def can_see_combined(user):
    return user.is_authenticated and access.groups_with_perm(user, Perm.COMBINED_VIEW).exists()


def combined_figures(request, where):
    """Log the opening (before the read-only part), then work out the figures read-only."""
    from apps.core import audit

    from . import combined

    groups = list(access.groups_with_perm(request.user, Perm.COMBINED_VIEW))
    audit.record("combined_view_opened", request=request, institute=None, group=groups[0] if groups else None,
                 changes={"where": where, "groups": [g.slug for g in groups]})
    return combined.combined(request.user)


class CombinedView(LoginRequiredMixin, View):
    """All institutes of the chairman's group, side by side. Read-only: only GET is accepted."""

    http_method_names = ["get", "head", "options"]

    def get(self, request):
        if not can_see_combined(request.user):
            from apps.core.mixins import deny

            deny(request, "combined view not allowed")
        return render(request, "dashboards/combined.html", {
            "c": combined_figures(request, "page"), "as_of": timezone.localtime(), "all_institutes": True,
            "title": _("All institutes"), "pages": []})
