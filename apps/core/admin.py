from django.contrib import admin
from django.contrib.auth.models import Group as DjangoAuthGroup

from . import audit
from .models import AuditEvent, Group, Institute, Membership

# Roles live in apps/core/roles.py, not in Django's auth groups. Hide those to avoid confusion.
admin.site.unregister(DjangoAuthGroup)


class AuditedAdmin(admin.ModelAdmin):
    """Writes an audit entry whenever the admin creates or changes a record."""

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        name = obj._meta.model_name
        audit.record(
            f"{name}_{'updated' if change else 'created'}",
            request=request,
            target=obj,
            institute=obj if isinstance(obj, Institute) else None,
            group=obj if isinstance(obj, Group) else getattr(obj, "group", None),
            changes={"fields": form.changed_data} if change else {},
        )

    def has_delete_permission(self, request, obj=None):
        return False  # deactivate instead (is_active)


class InstituteInline(admin.TabularInline):
    model = Institute
    extra = 0
    fields = ("name", "code", "is_active")
    show_change_link = True
    can_delete = False


@admin.register(Group)
class GroupAdmin(AuditedAdmin):
    list_display = ("name", "slug", "is_active", "is_demo", "created_at")
    readonly_fields = ("is_demo",)  # set only by seed_dev_data
    prepopulated_fields = {"slug": ("name",)}
    inlines = [InstituteInline]


@admin.register(Institute)
class InstituteAdmin(AuditedAdmin):
    list_display = ("name", "code", "group", "is_active", "created_at")
    list_filter = ("group", "is_active")
    search_fields = ("name", "code")


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Membership)
class MembershipAdmin(ReadOnlyAdmin):
    """Read-only here: grant and remove roles on the Access page (/access/) so it is audited."""

    list_display = ("user", "role", "group", "institute", "granted_at", "ended_at")
    list_filter = ("role", "group", "institute")
    search_fields = ("user__email",)


@admin.register(AuditEvent)
class AuditEventAdmin(ReadOnlyAdmin):
    list_display = ("occurred_at", "actor_email", "action", "institute", "target_repr", "full_access", "ip_address")
    list_filter = ("action", "full_access", "group", "institute")
    search_fields = ("actor_email", "action", "target_repr")
    date_hierarchy = "occurred_at"
