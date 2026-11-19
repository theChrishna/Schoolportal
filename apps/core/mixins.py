from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from . import audit


def deny(request, reason, **changes):
    """Log the refusal and return 403."""
    audit.record("access_denied", request=request, changes={"reason": reason, "path": request.path, **changes})
    raise PermissionDenied(reason)


class InstitutePermissionRequiredMixin(LoginRequiredMixin):
    """
    For pages that work inside one institute.

    Set `permission_required = Perm.X`. The user must have an active institute
    and that permission there.
    """

    permission_required = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if request.tenant.institute is None:
            if request.tenant.needs_selection:
                url = reverse("core:select_institute")
                return redirect(f"{url}?{urlencode({'next': request.path})}")
            deny(request, "no institute")
        if self.permission_required and not request.tenant.can(self.permission_required):
            deny(request, "missing permission", permission=self.permission_required)
        return super().dispatch(request, *args, **kwargs)
