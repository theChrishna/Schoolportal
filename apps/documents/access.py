"""
Which document categories a person may view, upload or verify in an institute.

A role grants a document permission for every category, unless roles.py
DOCUMENT_CATEGORY_LIMITS limits it. With several roles, the most open one wins.
"""

from apps.core import access
from apps.core.roles import DOCUMENT_CATEGORIES, DOCUMENT_CATEGORY_LIMITS, ROLE_PERMISSIONS, Role

ALL_CATEGORIES = frozenset(DOCUMENT_CATEGORIES)


def categories_for(user, institute, perm):
    allowed = set()
    for role in access.roles_at(user, institute):
        role = Role(role)
        if perm in ROLE_PERMISSIONS[role]:
            allowed |= DOCUMENT_CATEGORY_LIMITS.get(role, ALL_CATEGORIES)
    return frozenset(allowed)


def request_categories(request, perm):
    """Cached per request, since a page checks this several times."""
    cache = request.__dict__.setdefault("_document_categories", {})
    if perm not in cache:
        cache[perm] = categories_for(request.user, request.tenant.institute, perm)
    return cache[perm]
