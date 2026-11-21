"""
All document writes and file openings go through here, so audit entries and
rules (versions, one review per version, category limits) live in one place.
"""

from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.core.roles import Perm

from . import storage
from .access import request_categories
from .defaults import STANDARD_TYPES
from .models import DocumentType, DocumentVersion, StudentDocument, VersionStatus


class NotAllowed(Exception):
    pass


# --- Visibility ----------------------------------------------------------------


def visible_documents(request, student):
    """The student's documents in categories this person may view."""
    categories = request_categories(request, Perm.DOCUMENTS_VIEW)
    return (
        StudentDocument.objects.filter(student=student, document_type__category__in=categories)
        .select_related("document_type", "current_version", "current_version__uploaded_by",
                        "current_version__reviewed_by")
    )


def uploadable_types(request):
    categories = request_categories(request, Perm.DOCUMENTS_UPLOAD)
    return DocumentType.objects.filter(is_active=True, category__in=categories)


def can_verify(request, document):
    return document.document_type.category in request_categories(request, Perm.DOCUMENTS_VERIFY)


def can_upload(request, document_type):
    return document_type.category in request_categories(request, Perm.DOCUMENTS_UPLOAD)


# --- Checklist -------------------------------------------------------------------


@dataclass
class Checklist:
    required: int = 0
    submitted: int = 0
    verified: int = 0
    missing: list = field(default_factory=list)  # required DocumentTypes not submitted


def checklist(request, student, documents):
    """Required types (that this person may see) against the student's current files."""
    categories = request_categories(request, Perm.DOCUMENTS_VIEW)
    required = DocumentType.objects.filter(is_active=True, is_required=True, category__in=categories)
    best = {}  # type id -> best status among the student's documents of that type
    rank = {VersionStatus.VERIFIED: 2, VersionStatus.UPLOADED: 1}
    for doc in documents:
        if doc.current_version:
            status = doc.current_version.status
            if rank.get(status, 0) > rank.get(best.get(doc.document_type_id), 0):
                best[doc.document_type_id] = status
    result = Checklist()
    for t in required:
        result.required += 1
        status = best.get(t.pk)
        if status in rank:
            result.submitted += 1
            result.verified += status == VersionStatus.VERIFIED
        else:
            result.missing.append(t)
    return result


def checklist_rows(request, student):
    """One line per must-have kind of document: (kind, status word). For printed summaries."""
    categories = request_categories(request, Perm.DOCUMENTS_VIEW)
    rank = {VersionStatus.VERIFIED: 3, VersionStatus.UPLOADED: 2, VersionStatus.REJECTED: 1}
    best = {}
    for doc in visible_documents(request, student):
        v = doc.current_version
        if v and rank[v.status] > rank.get(best.get(doc.document_type_id), 0):
            best[doc.document_type_id] = v.status
    rows = []
    for t in DocumentType.objects.filter(is_active=True, is_required=True, category__in=categories):
        status = best.get(t.pk)
        rows.append((t.name, VersionStatus(status).label if status else _("Missing")))
    return rows


def missing_by_student(request, students):
    """{student id: [missing must-have kinds]} for the given students (that this person may see)."""
    categories = request_categories(request, Perm.DOCUMENTS_VIEW)
    required = list(DocumentType.objects.filter(is_active=True, is_required=True, category__in=categories))
    have = set(
        StudentDocument.objects.filter(
            student__in=students,
            document_type__in=required,
            current_version__status__in=[VersionStatus.UPLOADED, VersionStatus.VERIFIED],
        ).values_list("student_id", "document_type_id")
    )
    return {
        s.pk: [t for t in required if (s.pk, t.pk) not in have]
        for s in students
    }


def next_missing_type(request, student):
    """The first must-have kind of document the student still needs that this person may add."""
    documents = list(visible_documents(request, student))
    uploadable = set(uploadable_types(request).values_list("pk", flat=True))
    return next((t for t in checklist(request, student, documents).missing if t.pk in uploadable), None)


# --- Upload / replace ------------------------------------------------------------


def download_name(student, document_type, version_number, kind):
    return f"{student.admission_number}-{document_type.code}-v{version_number}.{kind}"


def upload(*, request, student, document_type, checked, title="", document=None):
    """
    Store a checked file as a new document, or as a new version of `document`.
    The file is stored first; if saving the records fails, the stored file is removed.
    """
    if not can_upload(request, document_type):
        raise NotAllowed(_("You can't add this kind of document."))
    if document is None and not document_type.allow_multiple:
        if StudentDocument.objects.filter(student=student, document_type=document_type).exists():
            raise NotAllowed(_("%(name)s already has a %(kind)s. To change it, use “Upload a new copy” on the Documents tab.") % {"name": student.full_name, "kind": document_type.name})

    next_number = 1
    if document is not None:
        next_number = (document.versions.aggregate(n=Max("version_number"))["n"] or 0) + 1
    key = storage.new_key(request.tenant.institute.pk, checked.kind)
    storage.put(key, checked.data, checked.content_type,
                download_name(student, document_type, next_number, checked.kind))
    try:
        with transaction.atomic():
            if document is None:
                document = StudentDocument.objects.create(
                    student=student, document_type=document_type, title=title
                )
            version = DocumentVersion.objects.create(
                document=document,
                version_number=next_number,
                storage_key=key,
                original_name=checked.original_name,
                content_type=checked.content_type,
                size=checked.size,
                sha256=checked.sha256,
                uploaded_by=request.user,
            )
            document.current_version = version
            document.save(update_fields=["current_version", "updated_at"])
            audit.record(
                "document_uploaded",
                request=request,
                target=version,
                changes={"student_id": student.pk, "type": document_type.code, "version": next_number},
            )
    except Exception:
        storage.delete(key)
        raise
    return version


# --- Review ----------------------------------------------------------------------


def _reviewable(request, document):
    if not can_verify(request, document):
        raise NotAllowed(_("You can't check this kind of document."))
    version = document.current_version
    if version is None or version.status != VersionStatus.UPLOADED:
        raise NotAllowed(_("This copy was already marked. Only a copy that is waiting to be checked can be marked."))
    return version


@transaction.atomic
def verify(*, request, document):
    version = _reviewable(request, document)
    version.status = VersionStatus.VERIFIED
    version.reviewed_by = request.user
    version.reviewed_at = timezone.now()
    version.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
    audit.record("document_verified", request=request, target=version)
    return version


@transaction.atomic
def reject(*, request, document, reason):
    version = _reviewable(request, document)
    version.status = VersionStatus.REJECTED
    version.reviewed_by = request.user
    version.reviewed_at = timezone.now()
    version.rejection_reason = reason
    version.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason", "updated_at"])
    audit.record("document_rejected", request=request, target=version, changes={"reason": reason[:200]})
    return version


# --- Opening -------------------------------------------------------------------


def open_link(*, request, version):
    """Log the opening, then return a short-lived link to the file."""
    document = version.document
    audit.record(
        "document_opened",
        request=request,
        target=version,
        changes={"student_id": document.student_id, "type": document.document_type.code,
                 "version": version.version_number},
    )
    return storage.signed_link(
        version.storage_key,
        version.content_type,
        download_name(document.student, document.document_type, version.version_number, version.extension),
    )


def access_log(version_ids):
    from apps.core.models import AuditEvent

    return AuditEvent.objects.filter(
        action="document_opened", target_type="documents.documentversion",
        target_id__in=[str(v) for v in version_ids],
    ).order_by("-occurred_at")


# --- Types -----------------------------------------------------------------------


def add_standard_types():
    """Add the standard document types to the current institute (skips existing codes)."""
    existing = set(DocumentType.objects.values_list("code", flat=True))
    added = 0
    for order, t in enumerate(STANDARD_TYPES, start=1):
        if t["code"] not in existing:
            DocumentType.objects.create(sort_order=order * 10, **t)
            added += 1
    return added
