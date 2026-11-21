from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel
from apps.core.roles import DOCUMENT_CATEGORIES


class DocumentType(TenantModel):
    """A kind of document an institute collects (birth certificate, TC, fee receipt...)."""

    name = models.CharField(_("name"), max_length=100)
    code = models.CharField(
        _("short code (used in file names)"), max_length=20,
        help_text=_("Used when adding many scanned documents at once, for example TC or BIRTH."),
    )
    category = models.CharField(_("used for"), max_length=20, choices=list(DOCUMENT_CATEGORIES.items()))
    is_required = models.BooleanField(_("must have"), default=False)
    allow_multiple = models.BooleanField(
        _("more than one allowed"), default=False, help_text=_("For fee receipts, letters and similar.")
    )
    guidance = models.CharField(_("help text"), max_length=200, blank=True, help_text=_("A short note shown when someone adds this document."))
    is_active = models.BooleanField(_("in use"), default=True)
    sort_order = models.PositiveSmallIntegerField(_("position in lists"), default=100)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["institute", "name"], name="documents_type_name_unique"),
            models.UniqueConstraint(fields=["institute", "code"], name="documents_type_code_unique"),
        ]

    def __str__(self):
        return self.name


class StudentDocument(TenantModel):
    """One document of a student. Its files are DocumentVersions; the latest is current_version."""

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="documents")
    document_type = models.ForeignKey(DocumentType, on_delete=models.PROTECT, related_name="documents")
    title = models.CharField(_("title"), max_length=150, blank=True, help_text=_("Can be left empty. For example: Term 1 receipt."))
    current_version = models.ForeignKey(
        "DocumentVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["document_type__sort_order", "document_type__name", "created_at"]

    def __str__(self):
        return f"{self.document_type}{f' – {self.title}' if self.title else ''}"


class VersionStatus(models.TextChoices):
    UPLOADED = "uploaded", _("Waiting to be checked")
    VERIFIED = "verified", _("Checked")
    REJECTED = "rejected", _("Not acceptable")


class DocumentVersion(TenantModel):
    """One uploaded file. Never changed after upload except its review (verify or reject, once)."""

    document = models.ForeignKey(StudentDocument, on_delete=models.PROTECT, related_name="versions")
    version_number = models.PositiveIntegerField()
    storage_key = models.CharField(max_length=200, unique=True)  # random; never the original name
    original_name = models.CharField(max_length=150, blank=True)  # shown to staff only
    content_type = models.CharField(max_length=50)  # detected from the content, not the browser
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    uploaded_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=20, choices=VersionStatus.choices, default=VersionStatus.UPLOADED)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-version_number"]
        constraints = [
            models.UniqueConstraint(fields=["document", "version_number"], name="documents_version_unique"),
            models.CheckConstraint(
                condition=~Q(status=VersionStatus.REJECTED) | ~Q(rejection_reason=""),
                name="documents_rejection_needs_reason",
            ),
        ]

    def __str__(self):
        return f"{self.document} v{self.version_number}"

    @property
    def extension(self):
        return self.storage_key.rsplit(".", 1)[-1]


class BulkUpload(TenantModel):
    """
    One uploaded zip of documents, between preview and confirm.

    The zip is held in private storage and `rows` holds the check results only while
    the preview is open. Both are removed on import, cancel, or after 24 hours.
    """

    class State(models.TextChoices):
        PREVIEW = "preview", _("Checked, not saved yet")
        IMPORTED = "imported", _("Saved")
        CANCELLED = "cancelled", _("Cancelled")
        EXPIRED = "expired", _("Too old, not saved")

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    file_name = models.CharField(max_length=255)
    zip_key = models.CharField(max_length=200, blank=True)
    state = models.CharField(max_length=20, choices=State.choices, default=State.PREVIEW)
    rows = models.JSONField(default=list, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    error_count = models.PositiveIntegerField(default=0)
    warning_count = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.file_name} ({self.get_state_display()})"
