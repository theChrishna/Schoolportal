"""
The first run of a new portal (docs/first-run.md): "Let's set up your organisation", the setup checklist of an
institute, and "Add a person" on the Access page.
"""

import secrets

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.cache import never_cache

from . import access, audit, onboarding
from .blank_mode import blank_mode_warning
from .forms import AddPersonForm, InstituteForm, OrganisationForm
from .middleware import SESSION_KEY
from .mixins import deny
from .models import Group, Membership
from .roles import Perm

# Letters and digits that cannot be mistaken for each other (no 0/o, 1/l/i) for a password typed from paper.
_PASSWORD_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"


def temporary_password():
    """For example "k7mp-x2qd-9hwf": easy to read out and type, changed by the person at the first sign-in."""
    return "-".join("".join(secrets.choice(_PASSWORD_LETTERS) for _ in range(4)) for _ in range(3))


def after_first_run(request):
    """Where the platform admin goes once the organisation exists."""
    if onboarding.can_see_checklist(request):
        return redirect("core:checklist")
    return redirect("home")


class WelcomeView(LoginRequiredMixin, View):
    """"Let's set up your organisation": the first group and its first institute. Platform admin, no group yet."""

    template_name = "core/welcome.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not access.is_platform_admin(request.user):
            deny(request, "first run is for the platform admin")
        return super().dispatch(request, *args, **kwargs)

    def forms(self, data=None):
        return OrganisationForm(data, prefix="organisation"), InstituteForm(data, prefix="institute")

    def show(self, request, organisation, institute):
        return render(request, self.template_name, {
            "organisation_form": organisation, "institute_form": institute, "forms": [organisation, institute],
            "blank_mode_warning": blank_mode_warning(),
        })

    def get(self, request):
        if not onboarding.needs_first_run():
            return after_first_run(request)
        return self.show(request, *self.forms())

    def post(self, request):
        if not onboarding.needs_first_run():
            messages.info(request, _("The organisation is already set up."))
            return after_first_run(request)
        organisation, institute = self.forms(request.POST)
        if not (organisation.is_valid() and institute.is_valid()):
            return self.show(request, organisation, institute)
        group, first = onboarding.create_organisation(
            request, group_name=organisation.cleaned_data["name"], slug=organisation.cleaned_data["slug"],
            institute_name=institute.cleaned_data["name"], institute_code=institute.cleaned_data["code"])
        messages.success(request, _("%(group)s and %(institute)s are ready.") % {"group": group.name,
                                                                                "institute": first.name})
        if first in access.user_institutes(request.user):
            # Full access mode (blank mode, or a demo group named in .env): straight to the setup checklist.
            request.session[SESSION_KEY] = first.pk
            return redirect("core:checklist")
        messages.info(request, _("Next, add the chairman and the head of the institute. They set up the institute "
                                 "with the setup checklist."))
        return redirect("core:access_add_person")


class ChecklistView(LoginRequiredMixin, View):
    """The setup checklist of the active institute (chairman, head, platform admin in full access mode)."""

    template_name = "core/checklist.html"

    def get(self, request):
        if request.tenant.institute is None:
            if request.tenant.needs_selection:
                return redirect(f"{_select_url()}?next={request.path}")
            if access.is_platform_admin(request.user) and onboarding.needs_first_run():
                return redirect("core:welcome")
        if not onboarding.can_see_checklist(request):
            deny(request, "setup checklist not allowed")
        steps = onboarding.checklist(request)
        done, total = onboarding.progress(steps)
        return render(request, self.template_name, {
            "steps": steps, "done": done, "total": total, "blank_mode_warning": blank_mode_warning(),
        })


def _select_url():
    from django.urls import reverse

    return reverse("core:select_institute")


@method_decorator(never_cache, name="dispatch")  # the page with the temporary password is never kept
class AddPersonView(LoginRequiredMixin, View):
    """A new sign-in and its role in one step (platform admin only, for now). The password is shown once."""

    template_name = "core/access_add_person.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if not access.has_platform_perm(request.user, Perm.ACCESS_MANAGE):
                deny(request, "access management not allowed")
            if onboarding.needs_first_run():
                return redirect("core:welcome")
        return super().dispatch(request, *args, **kwargs)

    def form(self, data=None):
        return AddPersonForm(data, groups=list(Group.objects.filter(is_active=True)))

    def get(self, request):
        return render(request, self.template_name, {"form": self.form()})

    def post(self, request):
        form = self.form(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        data = form.cleaned_data
        first, _sep, rest = data["name"].strip().partition(" ")
        password = temporary_password()
        with transaction.atomic():
            person = get_user_model().objects.create_user(
                email=data["email"], password=password, first_name=first, last_name=rest.strip(),
                must_change_password=True)  # set by someone else: they choose their own at the first sign-in
            audit.record("person_added", request=request, target=person, institute=None, group=data["group"],
                         changes={"user": person.email, "name": data["name"].strip()})
            membership = Membership.objects.create(user=person, role=data["role"], group=data["group"],
                                                   institute=data["institute"], granted_by=request.user)
            audit.record("access_granted", request=request, target=membership, institute=membership.institute,
                         group=membership.group, changes={"user": person.email, "role": membership.role,
                                                          "scope": membership.scope_label})
        return render(request, "core/access_person_added.html", {
            "person": person, "membership": membership, "password": password,
        })
