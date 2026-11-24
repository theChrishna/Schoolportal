"""
"Change my password" for every signed-in person, and the rule that a password set
by someone else (an administrator) must be changed at the next sign-in.
"""

from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views import View

from apps.core import audit


class ChangeMyPasswordForm(PasswordChangeForm):
    error_messages = {
        **PasswordChangeForm.error_messages,
        "password_incorrect": gettext_lazy("Your current password is not right. Please type it again."),
        "password_mismatch": gettext_lazy("The two new passwords are not the same. Please type them again."),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = gettext_lazy("Your current password")
        self.fields["new_password1"].label = gettext_lazy("New password")
        self.fields["new_password2"].label = gettext_lazy("New password again")
        self.fields["new_password2"].help_text = gettext_lazy("Type the same new password again, to be sure.")
        for name in ("old_password", "new_password1", "new_password2"):
            self.fields[name].widget = forms.PasswordInput(attrs={"autocomplete": "current-password" if name == "old_password" else "new-password"})
        self.fields["old_password"].widget.attrs["autofocus"] = True


class ChangeMyPasswordView(LoginRequiredMixin, View):
    template_name = "accounts/change_password.html"

    def get(self, request):
        return render(request, self.template_name, {"form": ChangeMyPasswordForm(request.user)})

    def post(self, request):
        form = ChangeMyPasswordForm(request.user, request.POST)
        if form.is_valid():
            user = form.user
            user._skip_forced_change = True  # the person chose it themselves
            user.must_change_password = False
            form.save()
            update_session_auth_hash(request, user)  # stay signed in
            audit.record("password_changed", request=request, institute=None)
            messages.success(request, _("Your password was changed. Use the new password next time you sign in."))
            return redirect("home")
        return render(request, self.template_name, {"form": form})


class ForcePasswordChangeMiddleware:
    """While must_change_password is set, every page leads to "Change my password"."""

    ALLOWED_PREFIXES = ("/accounts/password/", "/accounts/logout/", "/accounts/language/", "/accounts/me/", "/static/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and user.must_change_password
            and not request.path.startswith(self.ALLOWED_PREFIXES)
        ):
            messages.info(request, _(
                "Your password was set by someone else. Please choose your own password before you continue."
            ))
            return redirect(reverse("accounts:change_password"))
        return self.get_response(request)
