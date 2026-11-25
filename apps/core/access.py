"""
Who can do what, where.

All checks go through these functions, which read active Memberships and
ROLE_PERMISSIONS in roles.py. `is_superuser` never grants access to tenant data.

Platform admin full access mode (draft, changed by choice; docs/roles-and-tenancy.md): when the setting
PLATFORM_ADMIN_FULL_ACCESS is on, the platform admin holds the chairman role in every group named in
PLATFORM_ADMIN_FULL_ACCESS_GROUPS that is active and marked as demo (Group.is_demo). The chairman role already has
every institute permission, with no document category limit, so this is the same as the chairman plus every
institute role. Other groups stay invisible. With the setting off, nothing here changes.

In blank mode (PORTAL_MODE=blank, docs/first-run.md) the names are not needed: full access covers every active
group marked as demo in the blank database (the first group made there is marked as demo automatically).
"""

from django.conf import settings
from django.db.models import Q

from .models import Group, Institute, Membership
from .roles import ROLE_PERMISSIONS, Role


def active_memberships(user):
    if user is None or not user.is_authenticated or not user.is_active:
        return Membership.objects.none()
    return Membership.objects.active().filter(user=user).select_related("group", "institute")


def _full_access_setting_on():
    """The setting is on and covers something: named groups, or (blank mode only) every demo group."""
    if not settings.PLATFORM_ADMIN_FULL_ACCESS:
        return False
    return bool(settings.PLATFORM_ADMIN_FULL_ACCESS_GROUPS) or getattr(settings, "BLANK_MODE", False)


def _full_access_group_ids(memberships):
    """Ids of the groups where these memberships give full access mode (empty unless the setting is on)."""
    if not _full_access_setting_on():
        return set()
    if not any(m.role == Role.PLATFORM_ADMIN for m in memberships):
        return set()
    groups = Group.objects.filter(is_active=True, is_demo=True)
    if not getattr(settings, "BLANK_MODE", False):
        groups = groups.filter(slug__in=settings.PLATFORM_ADMIN_FULL_ACCESS_GROUPS)
    return set(groups.values_list("pk", flat=True))


def full_access_groups(user):
    """Groups where this person works in full access mode. Empty for everyone but the platform admin."""
    return Group.objects.filter(pk__in=_full_access_group_ids(list(active_memberships(user)))).order_by("name")


def in_full_access_mode(user):
    """True if this person works in full access mode in at least one group (no database query when it is off)."""
    if not _full_access_setting_on():
        return False
    return bool(_full_access_group_ids(list(active_memberships(user))))


def full_access_at(user, institute):
    """True if this person works in full access mode in `institute`."""
    if institute is None or not institute.is_active:
        return False
    return institute.group_id in _full_access_group_ids(list(active_memberships(user)))


def user_institutes(user):
    """Institutes this person can work in: their own, or every institute of a chairman's group."""
    memberships = list(active_memberships(user))
    institute_ids = {m.institute_id for m in memberships if m.institute_id}
    chairman_groups = {m.group_id for m in memberships if m.role == Role.CHAIRMAN}
    chairman_groups |= _full_access_group_ids(memberships)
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
    memberships = list(active_memberships(user))
    for m in memberships:
        if m.institute_id == institute.pk:
            roles.add(m.role)
        elif m.role == Role.CHAIRMAN and m.group_id == institute.group_id and institute.is_active:
            roles.add(m.role)
    if institute.is_active and institute.group_id in _full_access_group_ids(memberships):
        roles.add(Role.CHAIRMAN.value)  # full access mode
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
    memberships = list(active_memberships(user))
    group_ids = {
        m.group_id
        for m in memberships
        if m.group_id and m.institute_id is None and perm in ROLE_PERMISSIONS[Role(m.role)]
    }
    if perm in ROLE_PERMISSIONS[Role.CHAIRMAN]:
        group_ids |= _full_access_group_ids(memberships)  # full access mode
    return Group.objects.filter(pk__in=group_ids, is_active=True)


def is_platform_admin(user):
    return active_memberships(user).filter(role=Role.PLATFORM_ADMIN).exists()
