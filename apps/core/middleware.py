from functools import cached_property

from . import access
from .roles import DATA_TOOL_PERMISSIONS, Perm
from .tenancy import reset_current_institute, set_current_institute

SESSION_KEY = "active_institute_id"


class TenantContext:
    """What the current request may see. Available as `request.tenant` (also in templates)."""

    def __init__(self, user, institute, institutes):
        self.user = user
        self.institute = institute  # the active institute, or None
        self.institutes = institutes  # every institute this person can switch to

    @cached_property
    def perms(self):
        """Permission names the user has in the active institute."""
        return access.permissions_at(self.user, self.institute)

    def can(self, perm):
        return perm in self.perms

    @cached_property
    def can_view_access_page(self):
        return access.groups_with_perm(self.user, Perm.ACCESS_VIEW).exists()

    @cached_property
    def has_data_tools(self):
        if self.can_view_access_page:
            return True
        return bool(self.perms & (DATA_TOOL_PERMISSIONS | {Perm.DOCUMENTS_TYPES, Perm.STAFF_LISTS}))

    @property
    def needs_selection(self):
        return self.institute is None and len(self.institutes) > 1


class TenantMiddleware:
    """
    Picks the active institute for each request and sets the tenant scope.

    - The active institute is kept in the session and is re-checked on every request
      against the person's current memberships (access removed = gone at once).
    - A person with exactly one institute gets it automatically.
    - The scope is always reset when the request ends.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        institute = None
        institutes = []

        if user is not None and user.is_authenticated:
            institutes = list(access.user_institutes(user))
            selected_id = request.session.get(SESSION_KEY)
            institute = next((i for i in institutes if i.pk == selected_id), None)
            if institute is None and selected_id is not None:
                del request.session[SESSION_KEY]  # no longer allowed (or never was)
            if institute is None and len(institutes) == 1:
                institute = institutes[0]
                request.session[SESSION_KEY] = institute.pk

        request.tenant = TenantContext(user, institute, institutes)
        token = set_current_institute(institute)
        try:
            return self.get_response(request)
        finally:
            reset_current_institute(token)
