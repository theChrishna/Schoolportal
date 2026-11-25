from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .roles import INSTITUTE_ROLES, ROLE_SCOPE, Role, Scope
from .tenancy import TenantModel  # noqa: F401  (re-exported for other apps)


class Group(models.Model):
    """The organisation: the top-level tenant. Another customer group = another Group."""

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=60, unique=True)
    is_active = models.BooleanField(default=True)
    # True only for FAKE demo groups (set by seed_dev_data, read-only in the Django admin). The platform admin's
    # full access mode (PLATFORM_ADMIN_FULL_ACCESS) works only in groups marked as demo.
    is_demo = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "institute group"
        verbose_name_plural = "institute groups"

    def __str__(self):
        return self.name


class Institute(models.Model):
    """An independent institute (its own legal entity) inside a Group."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="institutes")
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=20, help_text=_("Short code, different for each institute in the group."))
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["group__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["group", "code"], name="core_institute_code_per_group"),
        ]

    def __str__(self):
        return self.name


class MembershipQuerySet(models.QuerySet):
    def active(self):
        """Memberships that currently give access."""
        return self.filter(
            Q(ended_at__isnull=True),
            Q(user__is_active=True),
            Q(group__isnull=True) | Q(group__is_active=True),
            Q(institute__isnull=True) | Q(institute__is_active=True),
        )


class Membership(models.Model):
    """
    One role assignment: a person has a role at a scope.

    - Platform admin: no group, no institute (whole platform).
    - Chairman: a group, no institute (every institute in the group).
    - Other roles: a group and an institute in that group.

    Removing access ends the membership; rows are not deleted.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships"
    )
    role = models.CharField(max_length=30, choices=Role.choices)
    group = models.ForeignKey(
        Group, on_delete=models.PROTECT, null=True, blank=True, related_name="memberships"
    )
    institute = models.ForeignKey(
        Institute, on_delete=models.PROTECT, null=True, blank=True, related_name="memberships"
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    granted_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    objects = MembershipQuerySet.as_manager()

    class Meta:
        ordering = ["-granted_at"]
        constraints = [
            models.CheckConstraint(
                name="core_membership_role_matches_scope",
                condition=(
                    Q(role=Role.PLATFORM_ADMIN, group__isnull=True, institute__isnull=True)
                    | Q(role=Role.CHAIRMAN, group__isnull=False, institute__isnull=True)
                    | Q(role__in=INSTITUTE_ROLES, group__isnull=False, institute__isnull=False)
                ),
            ),
            models.UniqueConstraint(
                fields=["user", "role", "group", "institute"],
                condition=Q(ended_at__isnull=True),
                nulls_distinct=False,
                name="core_membership_one_active_role_per_scope",
                violation_error_message=_("This person already has this role there."),
            ),
        ]

    def __str__(self):
        return f"{self.user} – {self.get_role_display()} – {self.scope_label}"

    @property
    def scope(self):
        return ROLE_SCOPE[Role(self.role)]

    @property
    def scope_label(self):
        if self.institute_id:
            return str(self.institute)
        if self.group_id:
            return gettext("%(group)s (all institutes in the group)") % {"group": self.group}
        return gettext("The whole system")

    @property
    def is_active(self):
        return self.ended_at is None

    def clean(self):
        super().clean()
        if self.institute_id:
            if self.group_id and self.group_id != self.institute.group_id:
                raise ValidationError(_("This institute is not part of the chosen group. Choose an institute of that group."))
        if self.role:
            scope = ROLE_SCOPE[Role(self.role)]
            if scope == Scope.INSTITUTE and not self.institute_id:
                raise ValidationError(_("This role is for one institute. Choose the institute."))
            if scope == Scope.GROUP and (not self.group_id or self.institute_id):
                raise ValidationError(_("This role is for all institutes in a group. Choose the group, not one institute."))
            if scope == Scope.SYSTEM and (self.group_id or self.institute_id):
                raise ValidationError(_("This role is for the whole system. Do not choose a group or institute."))

    def save(self, *args, **kwargs):
        # The group always follows the institute, so the two can never disagree.
        if self.institute_id:
            self.group_id = self.institute.group_id
        super().save(*args, **kwargs)

    def end(self, ended_by):
        if self.ended_at is not None:
            return
        self.ended_at = timezone.now()
        self.ended_by = ended_by
        self.save(update_fields=["ended_at", "ended_by"])


class AuditEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionError("Audit events cannot be changed.")

    def delete(self):
        raise PermissionError("Audit events cannot be deleted.")


class AuditEvent(models.Model):
    """
    Who did what, when. Written only through apps.core.audit.record().

    Kept light while the design settles: entries can't be edited or deleted through
    the app, but there is no database trigger yet (see docs/LOCK-LATER.md).
    """

    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    actor_email = models.CharField(max_length=254, blank=True)
    group = models.ForeignKey(
        Group, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    institute = models.ForeignKey(
        Institute, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_repr = models.CharField(max_length=200, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    # The person acted in the platform admin's full access mode (PLATFORM_ADMIN_FULL_ACCESS).
    full_access = models.BooleanField(default=False)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(fields=["institute", "-occurred_at"], name="core_audit_institute_time"),
            models.Index(fields=["actor", "-occurred_at"], name="core_audit_actor_time"),
        ]

    def __str__(self):
        return f"{self.occurred_at:%Y-%m-%d %H:%M} {self.actor_email or 'system'} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit events cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit events cannot be deleted.")


class DatabaseMark(models.Model):
    """
    One row that says what this database is for: the demo data or a blank first-run copy (docs/first-run.md).

    Set by `manage.py mark_database` (run by scripts/blank-db.sh and seed_dev_data). The portal refuses to start
    when the mark and PORTAL_MODE disagree (apps/core/blank_mode.py), so blank mode can never open the demo data
    and the seed commands never fill the blank copy.
    """

    class Kind(models.TextChoices):
        DEMO = "demo", _("Demo data")
        BLANK = "blank", _("Blank copy for testing the first run")

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    marked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.CheckConstraint(name="core_databasemark_one_row", condition=Q(id=1))]

    def __str__(self):
        return self.get_kind_display()
