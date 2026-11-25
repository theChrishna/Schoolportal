from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View
from django.views.generic import TemplateView

from . import access, audit, onboarding
from .forms import GrantAccessForm
from .live import live_list
from .middleware import SESSION_KEY
from .mixins import deny
from .models import Group, Institute, Membership
from .roles import Perm, Role


class HomeView(LoginRequiredMixin, TemplateView):
    """Placeholder dashboard. Module pages are added in later steps."""

    template_name = "home.html"

    def get(self, request, *args, **kwargs):
        if onboarding.needs_first_run() and access.is_platform_admin(request.user):
            return redirect("core:welcome")  # a new portal: "Let's set up your organisation"
        if request.tenant.needs_selection:
            from apps.dashboards.views import can_see_combined

            # The chairman starts on the view of all institutes, with "Open this institute" on each row.
            return redirect("dashboards:combined" if can_see_combined(request.user) else "core:select_institute")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        institute = self.request.tenant.institute
        ctx["roles_here"] = sorted(str(Role(r).label) for r in access.roles_at(self.request.user, institute))
        if access.full_access_at(self.request.user, institute):
            ctx["roles_here"] = [_("System administrator in full access mode")]
        ctx["is_platform_admin"] = access.is_platform_admin(self.request.user)
        if institute:
            from django.utils import timezone

            from apps.dashboards.views import glance, pages_for

            ctx["glance"], ctx["as_of"] = glance(self.request), timezone.localtime()
            ctx["has_dashboard"] = bool(pages_for(self.request))
            ctx["checklist_progress"] = _unfinished_checklist(self.request)
            if not onboarding.can_see_checklist(self.request):
                # Office staff of an institute still being set up: say why their lists are empty, and who acts.
                ctx["basics_missing"] = onboarding.basics_missing()
            from apps.dashboards.views import can_see_combined, combined_figures

            if can_see_combined(self.request.user):
                ctx["combined"] = combined_figures(self.request, "home")
        if institute and self.request.tenant.can(Perm.STAFF_VIEW):
            from apps.staff.leave import waiting_count

            ctx["leave_waiting"] = waiting_count()
        if institute and self.request.tenant.can(Perm.FEES_APPROVE):
            from apps.fees.models import Concession

            from apps.fees.agreements import waiting_count as agreed_waiting

            ctx["concessions_waiting"] = (Concession.objects.filter(status=Concession.Status.ASKED).count()
                                          + agreed_waiting())
        return ctx


def _unfinished_checklist(request):
    """(done, total) of the setup checklist while it is not finished, for those who set the institute up; else None."""
    if not onboarding.can_see_checklist(request):
        return None
    done, total = onboarding.progress(onboarding.checklist(request))
    return (done, total) if done < total else None


class SelectInstituteView(LoginRequiredMixin, View):
    template_name = "core/select_institute.html"

    def get(self, request):
        return render(request, self.template_name, {"next": request.GET.get("next", "")})

    def post(self, request):
        try:
            chosen_id = int(request.POST.get("institute", ""))
        except ValueError:
            chosen_id = None
        institute = next((i for i in request.tenant.institutes if i.pk == chosen_id), None)
        if institute is None:
            deny(request, "institute not allowed", institute_id=request.POST.get("institute", ""))

        previous = request.tenant.institute
        request.session[SESSION_KEY] = institute.pk
        if previous is None or previous.pk != institute.pk:
            audit.record(
                "institute_switched",
                request=request,
                institute=institute,
                changes={"from": previous.pk if previous else None, "to": institute.pk},
            )

        next_url = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            next_url = reverse("home")
        return redirect(next_url)


# --- Access management --------------------------------------------------------


def _access_scope(request):
    """Return (groups the user may see, may they change access?). Denies if neither."""
    groups = access.groups_with_perm(request.user, Perm.ACCESS_VIEW)
    if not groups.exists():
        deny(request, "access page not allowed")
    can_manage = access.has_platform_perm(request.user, Perm.ACCESS_MANAGE)
    return groups, can_manage


def _require_manage(request):
    if not access.has_platform_perm(request.user, Perm.ACCESS_MANAGE):
        deny(request, "access management not allowed")


def _first_run_redirect(request):
    """The platform admin of a new portal (no group yet) starts with "Let's set up your organisation"."""
    if onboarding.needs_first_run() and access.is_platform_admin(request.user):
        return redirect("core:welcome")
    return None


class AccessListView(LoginRequiredMixin, View):
    template_name = "core/access_list.html"

    def get(self, request):
        if first_run := _first_run_redirect(request):
            return first_run
        groups, can_manage = _access_scope(request)
        sees_platform = access.has_platform_perm(request.user, Perm.ACCESS_VIEW)

        show_ended = request.GET.get("show") == "ended"
        memberships = Membership.objects.select_related(
            "user", "group", "institute", "granted_by", "ended_by"
        ).filter(ended_at__isnull=not show_ended)
        if sees_platform:
            memberships = memberships.filter(group__in=groups) | memberships.filter(group__isnull=True)
        else:
            memberships = memberships.filter(group__in=groups)

        institutes = Institute.objects.filter(group__in=groups).select_related("group")
        role = request.GET.get("role", "")
        if role in Role.values:
            memberships = memberships.filter(role=role)
        institute_id = request.GET.get("institute", "")
        if institute_id.isdigit():
            chosen = next((i for i in institutes if i.pk == int(institute_id)), None)
            if chosen is not None:
                # People who work in this institute: its own roles plus the group's chairman.
                memberships = memberships.filter(institute=chosen) | memberships.filter(
                    role=Role.CHAIRMAN, group_id=chosen.group_id, ended_at__isnull=not show_ended
                )

        memberships = list(memberships.order_by("group__name", "institute__name", "role", "user__email"))
        return live_list(
            request,
            self.template_name,
            "core/_access_results.html",
            {
                "memberships": memberships,
                "can_manage": can_manage,
                "show_ended": show_ended,
                "roles": Role.choices,
                "institutes": institutes,
                "selected_role": role,
                "selected_institute": institute_id,
            },
            found=ngettext("%(n)s role found", "%(n)s roles found", len(memberships)) % {"n": len(memberships)},
        )


class GrantAccessView(LoginRequiredMixin, View):
    template_name = "core/access_grant.html"

    def _form(self, request, data=None):
        return GrantAccessForm(data, groups=list(Group.objects.filter(is_active=True)))

    def get(self, request):
        _require_manage(request)
        if first_run := _first_run_redirect(request):
            return first_run
        return render(request, self.template_name, {"form": self._form(request)})

    def post(self, request):
        _require_manage(request)
        form = self._form(request, request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                with transaction.atomic():
                    membership = Membership.objects.create(
                        user=form.person,
                        role=data["role"],
                        group=data["group"],
                        institute=data["institute"],
                        granted_by=request.user,
                    )
                    audit.record(
                        "access_granted",
                        request=request,
                        target=membership,
                        institute=membership.institute,
                        group=membership.group,
                        changes={
                            "user": form.person.email,
                            "role": membership.role,
                            "scope": membership.scope_label,
                        },
                    )
            except IntegrityError:
                form.add_error(None, _("This person already has this role there. Nothing needs to change."))
            else:
                messages.success(
                    request,
                    _("%(email)s is now %(role)s at %(place)s.") % {"email": form.person.email, "role": membership.get_role_display(), "place": membership.scope_label},
                )
                return redirect("core:access_list")
        return render(request, self.template_name, {"form": form})


class RemoveAccessView(LoginRequiredMixin, View):
    template_name = "core/access_remove.html"

    def _membership(self, request, pk):
        _require_manage(request)
        membership = get_object_or_404(
            Membership.objects.select_related("user", "group", "institute"), pk=pk, ended_at__isnull=True
        )
        if membership.role == Role.PLATFORM_ADMIN:
            deny(request, "platform admin can only be removed with the management command")
        return membership

    def get(self, request, pk):
        return render(request, self.template_name, {"membership": self._membership(request, pk)})

    def post(self, request, pk):
        membership = self._membership(request, pk)
        with transaction.atomic():
            membership.end(ended_by=request.user)
            audit.record(
                "access_removed",
                request=request,
                target=membership,
                institute=membership.institute,
                group=membership.group,
                changes={
                    "user": membership.user.email,
                    "role": membership.role,
                    "scope": membership.scope_label,
                },
            )
        messages.success(
            request,
            _("%(email)s is no longer %(role)s at %(place)s.") % {"email": membership.user.email, "role": membership.get_role_display(), "place": membership.scope_label},
        )
        return redirect("core:access_list")


# --- Data tools ----------------------------------------------------------------


def data_tools_for(request):
    """The administrator tools this person may use, in the order shown."""
    tenant = request.tenant
    tools = []
    if onboarding.can_see_checklist(request):
        tools.append(("core:checklist", _("Setup checklist"),
                      _("Every step to set up this institute, in order, with what is done and what is not.")))
    if tenant.institute is not None:
        if tenant.can(Perm.STUDENTS_IMPORT):
            tools.append(("students:import", _("Add many students from a file"),
                          _("For starting out: add the existing students from an Excel or CSV file.")))
        if tenant.can(Perm.DOCUMENTS_BULK_UPLOAD):
            tools.append(("documents:bulk", _("Add many scanned documents at once"),
                          _("Upload one zip file with scanned documents for many students.")))
        if tenant.can(Perm.SCHOLARSHIPS_IMPORT):
            tools.append(("scholarships:import", _("Add the scholarship list from a file"),
                          _("Applicants and recipients from an Excel or CSV file, checked before saving.")))
        if tenant.can(Perm.ACADEMICS_SETUP):
            tools.append(("academics:years", _("Academic years"),
                          _("Add a year with its first and last day, and choose the current year.")))
            tools.append(("academics:classes", _("Classes and sections"),
                          _("The classes, their sections, and which class each one moves up to.")))
            from apps.academics.conversion import waiting_students

            waiting = waiting_students().count()
            if waiting:
                tools.append(("academics:convert", _("Check class names"),
                              _("%(count)s students still have only a typed class name. Turn the names into classes.") % {"count": waiting}))
        if tenant.can(Perm.STAFF_IMPORT):
            tools.append(("staff:import", _("Add many staff from a file"),
                          _("For starting out: add the existing staff from an Excel or CSV file.")))
        if tenant.can(Perm.STAFF_LISTS):
            tools.append(("staff:departments", _("Departments and designations"),
                          _("The lists used on staff records.")))
            tools.append(("staff:holidays", _("Holidays"), _("The holiday list of each year. Printable.")))
        if tenant.can(Perm.STAFF_SETUP):
            tools.append(("staff:working_days", _("Working days of the week"),
                          _("Which days are working days, and the Saturday rule.")))
            tools.append(("staff:leave_kinds", _("Kinds of leave"),
                          _("Casual, earned, medical leave and others: days a year and the rules of each.")))
            tools.append(("staff:leave_year", _("Leave year"),
                          _("Set up the leave year, and start the new leave year once a year.")))
            tools.append(("staff:leave_opening", _("Opening leave balances"),
                          _("For starting out: the days of leave each person still has.")))
        if tenant.can(Perm.FINANCE_SETUP):
            tools.append(("finance:receipt_details", _("Details printed on receipts"),
                          _("The institute's legal name, address and phone number at the top of each receipt.")))
            tools.append(("finance:accounts", _("Money accounts"),
                          _("Cash in hand, cheques waiting to clear, and the institute's bank accounts.")))
        if tenant.can(Perm.FEES_SETUP):
            tools.append(("fees:setup", _("Fee structure"),
                          _("Kinds of fee, instalment plans, the fee of each class, and creating the fee charges.")))
            tools.append(("fees:agreed_rule", _("Rules for agreed fees"),
                          _("How much less than the standard fee takes effect at once when a fee is agreed at admission.")))
        if tenant.can(Perm.STUDENTS_PROMOTE):
            tools.append(("academics:promote", _("Move students to the next year"),
                          _("Once a year, class by class: move up, repeat, completed the course, or left.")))
        if tenant.can(Perm.DOCUMENTS_TYPES):
            tools.append(("documents:types", _("Documents we collect"),
                          _("Choose which documents every student must give.")))
    if tenant.can_view_access_page:
        tools.append(("core:access_list", _("Who can use the portal"),
                      _("See who has access, and their roles.")))
    return tools


class DataToolsView(LoginRequiredMixin, View):
    def get(self, request):
        if first_run := _first_run_redirect(request):
            return first_run
        tools = data_tools_for(request)
        if not tools:
            deny(request, "data tools not allowed")
        from .blank_mode import blank_mode_warning
        from .full_access import problems

        return render(request, "core/data_tools.html", {
            "blank_mode_warning": blank_mode_warning(),
            "checklist_progress": _unfinished_checklist(request),
            "tools": [(reverse(name) if name else None, title, text) for name, title, text in tools],
            # Shown to those who can see the Access page (platform admin, chairman).
            "full_access_problems": problems() if request.tenant.can_view_access_page else [],
        })
