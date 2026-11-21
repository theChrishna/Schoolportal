"""
Bulk upload of existing documents from a zip file.

File names inside the zip: <admission number>__<type code>.<pdf|jpg|jpeg|png>
e.g. ARTS-00003__TC.pdf. Folders inside the zip are ignored (only the file name counts).

Flow: create_preview() checks every file and keeps the zip in private storage ->
preview page -> save() adds all documents at once (all or nothing).
Nothing is ever extracted to disk.
"""

import io
import zipfile
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.core.roles import Perm
from apps.students.models import Student
from apps.students.status import StudentStatus

from . import services, storage
from .access import request_categories
from .models import BulkUpload, DocumentType, StudentDocument
from .validation import FileRejected, check_file

MAX_ENTRIES = 1000
MAX_TOTAL_UNPACKED = 500 * 1024 * 1024
MAX_RATIO = 100  # unpacked/packed; higher looks like a zip bomb
EXPIRY = timedelta(hours=24)


class BulkFileError(Exception):
    """The zip as a whole can't be used."""


class BulkNotAllowed(Exception):
    pass


def _skip(name):
    base = name.rsplit("/", 1)[-1]
    return name.endswith("/") or name.startswith("__MACOSX/") or "/__MACOSX/" in name or base.startswith(".") or not base


def _unsafe(name):
    parts = name.replace("\\", "/").split("/")
    return name.startswith(("/", "\\")) or ".." in parts or ":" in parts[0]


def _entries(zf):
    infos = [i for i in zf.infolist() if not _skip(i.filename)]
    if not infos:
        raise BulkFileError(_("The zip file is empty. Put the scanned documents in it and try again."))
    if len(infos) > MAX_ENTRIES:
        raise BulkFileError(_("The zip file has %(count)s files, but the limit is %(max)s. Split it into smaller zip files.") % {"count": len(infos), "max": MAX_ENTRIES})
    if sum(i.file_size for i in infos) > MAX_TOTAL_UNPACKED:
        raise BulkFileError(_("The files in the zip file are too large in total. Split it into smaller zip files."))
    return infos


def _read(zf, info):
    """Read one entry, refusing anything over the size limit or suspiciously compressed."""
    max_bytes = settings.DOCUMENT_MAX_BYTES
    if info.file_size > max_bytes:
        raise FileRejected(_("The file is larger than %(limit)s MB. Scan it at a lower quality.") % {"limit": max_bytes // (1024 * 1024)})
    if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
        raise FileRejected(_("This file looks unsafe and was not opened. Add it on its own instead."))
    with zf.open(info) as f:
        data = f.read(max_bytes + 1)
    return data


def _check_entries(request, zf):
    """Check every file in the zip. Returns a list of row dicts (JSON-safe)."""
    allowed = request_categories(request, Perm.DOCUMENTS_UPLOAD)
    students = {
        s.admission_number: s
        for s in Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).only("id", "admission_number", "full_name")
    }
    types = {t.code.upper(): t for t in DocumentType.objects.filter(is_active=True)}
    existing = set(
        StudentDocument.objects.filter(document_type__allow_multiple=False)
        .values_list("student_id", "document_type_id")
    )
    seen = {}
    rows = []
    for info in _entries(zf):
        name = info.filename
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        row = {"entry": name[:200], "file": base[:150], "admission_number": "", "code": "",
               "student_id": None, "student_name": "", "type_id": None, "type_name": "",
               "errors": [], "warnings": []}
        rows.append(row)
        if _unsafe(name):
            row["errors"].append(_("This file is stored in an unsafe way inside the zip file. Make the zip file again from a normal folder."))
            continue
        stem, dot, ext = base.rpartition(".")
        if not dot or "__" not in stem:
            row["errors"].append(_("The file name must be the admission number, two underscores and the short code, for example ARTS-00003__TC.pdf"))
            continue
        number, _sep, code = stem.rpartition("__")
        row["admission_number"], row["code"] = number.strip(), code.strip().upper()

        student = students.get(row["admission_number"])
        if student is None:
            row["errors"].append(_("No student has the admission number %(number)s.") % {"number": row["admission_number"]})
        else:
            row["student_id"], row["student_name"] = student.pk, student.full_name
        doc_type = types.get(row["code"])
        if doc_type is None:
            row["errors"].append(_("No kind of document in use has the short code %(code)s.") % {"code": row["code"]})
        elif doc_type.category not in allowed:
            row["errors"].append(_("You can't add documents of the kind %(kind)s.") % {"kind": doc_type.name})
        else:
            row["type_id"], row["type_name"] = doc_type.pk, doc_type.name

        try:
            check_file(base, _read(zf, info))
        except FileRejected as exc:
            row["errors"].append(str(exc))

        if student and doc_type and not doc_type.allow_multiple:
            key = (student.pk, doc_type.pk)
            if key in seen:
                row["errors"].append(_("Same student and kind of document as %(file)s (only one %(kind)s per student).") % {"file": seen[key], "kind": doc_type.name})
            else:
                seen[key] = base
                if key in existing:
                    row["warnings"].append(_("Already has a %(kind)s: this becomes the next copy.") % {"kind": doc_type.name})
    return rows


def create_preview(*, request, uploaded):
    data = uploaded.read(settings.DOCUMENT_ZIP_MAX_BYTES + 1)
    if len(data) > settings.DOCUMENT_ZIP_MAX_BYTES:
        raise BulkFileError(_("The zip file is larger than %(limit)s MB. Split it into smaller zip files.") % {"limit": settings.DOCUMENT_ZIP_MAX_BYTES // (1024 * 1024)})
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BulkFileError(_("This is not a zip file, or it is damaged. Make the zip file again and upload it."))
    rows = _check_entries(request, zf)
    key = storage.new_key(request.tenant.institute.pk, "zip", prefix="bulk")
    storage.put(key, data, "application/zip", "bulk-upload.zip")
    return BulkUpload.objects.create(
        uploaded_by=request.user,
        file_name=uploaded.name[:255],
        zip_key=key,
        rows=rows,
        row_count=len(rows),
        error_count=sum(1 for r in rows if r["errors"]),
        warning_count=sum(1 for r in rows if r["warnings"] and not r["errors"]),
    )


def is_expired(batch):
    return batch.created_at < timezone.now() - EXPIRY


def save(*, request, batch):
    if batch.state == BulkUpload.State.PREVIEW and is_expired(batch):
        _finish(batch, BulkUpload.State.EXPIRED)
        raise BulkNotAllowed(_("This check is more than 24 hours old. Please upload the zip file again."))
    if batch.state != BulkUpload.State.PREVIEW:
        raise BulkNotAllowed(_("This zip file was already saved or cancelled."))
    if batch.error_count:
        raise BulkNotAllowed(_("Fix the files with problems and upload the zip file again."))

    zf = zipfile.ZipFile(io.BytesIO(storage.read(batch.zip_key)))
    rows = _check_entries(request, zf)  # re-check: things may have changed since the preview
    if any(r["errors"] for r in rows):
        raise BulkNotAllowed(_("Something changed since the check (for example a student or a kind of document). Please upload the zip file again."))

    stored_keys = []
    try:
        with transaction.atomic():
            infos = {i.filename: i for i in zf.infolist()}
            students = Student.objects.in_bulk([r["student_id"] for r in rows])
            types = DocumentType.objects.in_bulk([r["type_id"] for r in rows])
            for r in rows:
                student, doc_type = students[r["student_id"]], types[r["type_id"]]
                checked = check_file(r["file"], _read(zf, infos[r["entry"]]))
                document = None
                if not doc_type.allow_multiple:
                    document = StudentDocument.objects.filter(student=student, document_type=doc_type).first()
                version = services.upload(request=request, student=student, document_type=doc_type,
                                          checked=checked, document=document)
                stored_keys.append(version.storage_key)
            batch.imported_count = len(rows)
            audit.record("documents_bulk_uploaded", request=request, target=batch,
                         changes={"file": batch.file_name, "documents": len(rows)})
    except Exception:
        for key in stored_keys:  # the records were rolled back; remove their files too
            storage.delete(key)
        raise
    _finish(batch, BulkUpload.State.IMPORTED)
    return batch.imported_count


def cancel(*, request, batch):
    if batch.state == BulkUpload.State.PREVIEW:
        _finish(batch, BulkUpload.State.CANCELLED)
        audit.record("documents_bulk_cancelled", request=request, target=batch)


def _finish(batch, state):
    """Delete the held zip and the stored rows; keep the record with its counts."""
    if batch.zip_key:
        storage.delete(batch.zip_key)
    batch.state = state
    batch.zip_key = ""
    batch.rows = []
    batch.finished_at = timezone.now()
    batch.save(update_fields=["state", "zip_key", "rows", "finished_at", "imported_count", "updated_at"])


def clear_expired_bulk_uploads():
    """
    Remove held zips and rows of previews older than 24 hours, in every institute.
    Runs when the bulk upload page is opened and from `manage.py clear_expired_imports`.
    Deliberately uses `unscoped`: it only deletes, never reads the files.
    """
    cutoff = timezone.now() - EXPIRY
    expired = list(BulkUpload.unscoped.filter(state=BulkUpload.State.PREVIEW, created_at__lt=cutoff))
    for batch in expired:
        if batch.zip_key:
            storage.delete(batch.zip_key)
    BulkUpload.unscoped.filter(pk__in=[b.pk for b in expired]).update(
        state=BulkUpload.State.EXPIRED, zip_key="", rows=[], finished_at=timezone.now()
    )
    return len(expired)
