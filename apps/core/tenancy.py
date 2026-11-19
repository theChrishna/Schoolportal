"""
Tenant scoping: the one place that decides which institute's data a query can see.

The current institute is held in a context variable. TenantMiddleware sets it for
each request; scripts and tests use `tenant_scope(institute)`.

Fails closed: querying a TenantModel with no institute set raises NoTenantSelected
instead of returning every institute's rows.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.db import models

_current_institute = ContextVar("current_institute", default=None)


class NoTenantSelected(Exception):
    """A tenant-scoped query or save ran with no institute selected."""


class TenantViolation(Exception):
    """Code tried to write a row belonging to a different institute than the current one."""


def get_current_institute():
    return _current_institute.get()


def set_current_institute(institute):
    """Set the current institute. Returns a token for reset_current_institute()."""
    return _current_institute.set(institute)


def reset_current_institute(token):
    _current_institute.reset(token)


@contextmanager
def tenant_scope(institute):
    """Run a block of code as if `institute` were selected."""
    token = set_current_institute(institute)
    try:
        yield institute
    finally:
        reset_current_institute(token)


def require_current_institute():
    institute = get_current_institute()
    if institute is None:
        raise NoTenantSelected(
            "No institute is selected. Tenant data can only be read or written inside "
            "a request with an active institute, or inside `tenant_scope(institute)`."
        )
    return institute


class TenantManager(models.Manager):
    """Default manager for tenant tables: always filtered to the current institute."""

    def get_queryset(self):
        institute = require_current_institute()
        return (
            super()
            .get_queryset()
            .filter(group_id=institute.group_id, institute_id=institute.pk)
        )


class TenantModel(models.Model):
    """
    Base class for every business table (students, fees, scholarships, staff, payroll...).

    - `objects` only ever returns rows of the current institute (fails closed).
    - `unscoped` returns all rows. Use it only deliberately (scripts, data fixes).
    - save() fills in the institute from the current one, refuses any other institute,
      and always sets `group` from the institute.

    Postponed safeguards (cross-tenant FKs, bulk_create/update guards, DB constraints,
    row-level security) are listed in docs/LOCK-LATER.md.
    """

    group = models.ForeignKey("core.Group", on_delete=models.PROTECT, related_name="+")
    institute = models.ForeignKey("core.Institute", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()
    unscoped = models.Manager()

    class Meta:
        abstract = True

    def _check_tenant(self):
        current = require_current_institute()
        if self.institute_id is None:
            self.institute = current
        elif self.institute_id != current.pk:
            raise TenantViolation(
                f"{type(self).__name__} belongs to institute {self.institute_id}, "
                f"but the current institute is {current.pk}."
            )
        self.group_id = self.institute.group_id

    def save(self, *args, **kwargs):
        self._check_tenant()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._check_tenant()
        return super().delete(*args, **kwargs)
