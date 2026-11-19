"""
Who can do what, where.

All checks go through these functions, which read active Memberships and
ROLE_PERMISSIONS in roles.py. `is_superuser` never grants access to tenant data.
"""

from django.db.models import Q

from .models import Group, Institute, Membership
from .roles import ROLE_PERMISSIONS, Role


def active_memberships(user):
    if user is None or not user.is_authenticated or not user.is_active:
        return Membership.objects.none()
    return Membership.objects.active().filter(user=user).select_related("group", "institute")


def user_institutes(user):
    """Institutes this person can work in: their own, or every institute of a chairman's group."""
    memberships = list(active_memberships(user))
    institute_ids = {m.institute_id for m in memberships if m.institute_id}
    chairman_groups = {m.group_id for m in memberships if m.role == Role.CHAIRMAN}
    if not institute_ids and not chairman_groups:
        return Institute.objects.none()
    return (
        Institute.objects.filter(is_active=True, group__is_active=True)
        .filter(Q(pk__in=institute_ids) | Q(group_id__in=chairman_groups))
        .select_related("group")
        .order_by("group__name", "name")
    )


def roles_at(user, institute):
    """The roles this person holds that cover `institute`."""
    if institute is None:
        return set()
    roles = set()
    for m in active_memberships(user):
        if m.institute_id == institute.pk:
            roles.add(m.role)
        elif m.role == Role.CHAIRMAN and m.group_id == institute.group_id and institute.is_active:
            roles.add(m.role)
    return roles


def permissions_at(user, institute):
    perms = set()
    for role in roles_at(user, institute):
        perms |= ROLE_PERMISSIONS[Role(role)]
    return frozenset(perms)


def can(user, perm, institute):
    """True if this person may do `perm` in `institute`."""
    return perm in permissions_at(user, institute)


def has_platform_perm(user, perm):
    """Permissions from platform-wide roles (platform admin), not tied to an institute."""
    return any(
        perm in ROLE_PERMISSIONS[Role(m.role)]
        for m in active_memberships(user)
        if m.group_id is None and m.institute_id is None
    )


def groups_with_perm(user, perm):
    """Groups where this person holds a group-wide role (chairman) that has `perm`."""
    if has_platform_perm(user, perm):
        return Group.objects.filter(is_active=True)
    group_ids = {
        m.group_id
        for m in active_memberships(user)
        if m.group_id and m.institute_id is None and perm in ROLE_PERMISSIONS[Role(m.role)]
    }
    return Group.objects.filter(pk__in=group_ids, is_active=True)


def is_platform_admin(user):
    return active_memberships(user).filter(role=Role.PLATFORM_ADMIN).exists()
