"""
Add many staff from Excel (.xlsx) or CSV (Data tools, chairman and head only).

Same safety as the student import: read -> check every line -> preview -> save all or nothing.
New staff only. The checked lines (personal data) are kept only while the preview is open
(cleared on save, cancel, or after 24 hours).
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.core.exports import to_csv, to_xlsx
from apps.students.importer import GENDERS, ImportFileError, _parse_date, read_file
from apps.students.services import clean_text, normalize_phone

from . import services
from .models import Department, Designation, JobKind, StaffImport, StaffMember

IMPORT_EXPIRY = timedelta(hours=24)

COLUMNS = [
    ("staff_number", True, "S-001"),
    ("full_name", True, "Meena Fakename"),
    ("department", False, "Commerce"),
    ("designation", False, "Assistant Professor"),
    ("kind_of_job", True, "permanent"),
    ("joining_date", True, "01-07-2019"),
    ("gender", False, "female"),
    ("date_of_birth", False, "15-08-1985"),
    ("phone", False, "9876543210"),
    ("email", False, ""),
    ("address", False, "12 Fake Street, Demo Town"),
    ("emergency_contact_name", False, "Ravi Fakename"),
    ("emergency_contact_phone", False, "9812345678"),
]
COLUMN_NAMES = [c[0] for c in COLUMNS]
REQUIRED = [c[0] for c in COLUMNS if c[1]]
KINDS = {k.value: k for k in JobKind} | {"part-time": JobKind.PART_TIME, "part time": JobKind.PART_TIME,
                                          "parttime": JobKind.PART_TIME, "on probation": JobKind.PROBATION}


def _check_row(raw):
    errors, warnings, clean = [], [], {}
    for col in REQUIRED:
        if not clean_text(raw.get(col)):
            errors.append(_("%(column)s is empty; it must be filled in") % {"column": col})
    for field, column, limit in (("staff_number", "staff_number", 30), ("full_name", "full_name", 200),
                                 ("department", "department", 100), ("designation", "designation", 100),
                                 ("email", "email", 254), ("emergency_name", "emergency_contact_name", 200)):
        clean[field] = clean_text(raw.get(column))
        if len(clean[field]) > limit:
            errors.append(_("%(column)s is too long (at most %(limit)s letters)") % {"column": column, "limit": limit})
    clean["address"] = clean_text(raw.get("address"))
    kind = clean_text(raw.get("kind_of_job")).lower()
    if kind and kind not in KINDS:
        errors.append(_("kind_of_job '%(value)s' must be permanent, probation, contract, part_time or visiting") % {
            "value": raw.get("kind_of_job")})
    clean["job_kind"] = KINDS.get(kind, JobKind.PERMANENT)
    for field in ("joining_date", "date_of_birth"):
        try:
            day = _parse_date(raw.get(field))
            clean[field] = day.isoformat() if day else None
            if day and field == "date_of_birth" and day > timezone.localdate():
                errors.append(_("date_of_birth is a date in the future"))
        except ValueError as exc:
            errors.append(f"{field}: {exc}")
            clean[field] = None
    gender = clean_text(raw.get("gender")).lower()
    if gender and gender not in GENDERS:
        errors.append(_("gender '%(value)s' must be male, female or other") % {"value": raw.get("gender")})
    clean["gender"] = GENDERS.get(gender, "")
    for field, column in (("phone", "phone"), ("emergency_phone", "emergency_contact_phone")):
        try:
            clean[field] = normalize_phone(raw.get(column))
        except ValueError as exc:
            errors.append(f"{column}: {exc}")
            clean[field] = ""
    if clean["email"] and "@" not in clean["email"]:
        errors.append(_("email '%(value)s' is not an email address") % {"value": clean["email"]})
    if not clean["phone"]:
        warnings.append(_("phone number is empty"))
    return clean, errors, warnings


def check_rows(rows):
    results, seen = [], {}
    for i, raw in enumerate(rows, start=2):  # line 1 is the header
        clean, errors, warnings = _check_row(raw)
        key = clean["staff_number"].lower()
        if key:
            if key in seen:
                errors.append(_("staff number %(number)s is used twice in the file (also on line %(line)s)") % {
                    "number": clean["staff_number"], "line": seen[key]})
            else:
                seen[key] = i
        results.append({"row": i, "raw": raw, "clean": clean, "errors": errors, "warnings": warnings})
    existing = {n.lower() for n in StaffMember.objects.values_list("staff_number", flat=True)}
    departments = {d.name.lower() for d in Department.objects.all()}
    designations = {d.name.lower() for d in Designation.objects.all()}
    new_departments, new_designations = set(), set()
    for r in results:
        c = r["clean"]
        if c["staff_number"].lower() in existing:
            r["errors"].append(_("staff number %(number)s already belongs to a staff member of this institute") % {
                "number": c["staff_number"]})
        for value, known, new, word in ((c["department"], departments, new_departments, _("department")),
                                        (c["designation"], designations, new_designations, _("designation"))):
            if value and value.lower() not in known and value.lower() not in new:
                new.add(value.lower())
                r["warnings"].append(_("%(what)s “%(name)s” will be added") % {"what": word, "name": value})
    return results


def create_preview(*, uploaded, user):
    headers, rows = read_file(uploaded, required=REQUIRED)
    results = check_rows(rows)
    return StaffImport.objects.create(
        uploaded_by=user, file_name=uploaded.name[:255], headers=headers, rows=results, row_count=len(results),
        error_count=sum(1 for r in results if r["errors"]),
        warning_count=sum(1 for r in results if r["warnings"] and not r["errors"]))


class ImportNotAllowed(Exception):
    pass


def is_expired(batch):
    return batch.created_at < timezone.now() - IMPORT_EXPIRY


def save_import(*, request, batch):
    if batch.state == StaffImport.State.PREVIEW and is_expired(batch):
        _clear(batch, StaffImport.State.EXPIRED)
        raise ImportNotAllowed(_("This check is more than 24 hours old. Please upload the file again."))
    return _save_import(request, batch)


@transaction.atomic
def _save_import(request, batch):
    batch = StaffImport.objects.select_for_update().get(pk=batch.pk)
    if batch.state != StaffImport.State.PREVIEW:
        raise ImportNotAllowed(_("This file was already saved or cancelled."))
    if batch.error_count:
        raise ImportNotAllowed(_("Fix the problems in the file and upload it again."))
    existing = {n.lower() for n in StaffMember.objects.values_list("staff_number", flat=True)}
    clash = [r["clean"]["staff_number"] for r in batch.rows if r["clean"]["staff_number"].lower() in existing]
    if clash:
        raise ImportNotAllowed(_("Since the check, someone added staff with some of these staff numbers (for example "
                                 "%(number)s). Please upload the file again.") % {"number": clash[0]})
    departments = {d.name.lower(): d for d in Department.objects.all()}
    designations = {d.name.lower(): d for d in Designation.objects.all()}
    created = 0
    for r in batch.rows:
        c = r["clean"]
        dep = des = None
        if c["department"]:
            dep = departments.get(c["department"].lower()) or Department.objects.create(name=c["department"])
            departments[c["department"].lower()] = dep
        if c["designation"]:
            des = designations.get(c["designation"].lower()) or Designation.objects.create(name=c["designation"])
            designations[c["designation"].lower()] = des
        services.create_staff(request=None, actor=request.user, data={
            "staff_number": c["staff_number"], "full_name": c["full_name"], "department": dep, "designation": des,
            "job_kind": c["job_kind"], "joining_date": c["joining_date"], "gender": c["gender"],
            "date_of_birth": c["date_of_birth"], "phone": c["phone"], "email": c["email"], "address": c["address"],
            "emergency_name": c["emergency_name"], "emergency_phone": c["emergency_phone"]})
        created += 1
    batch.imported_count = created
    _clear(batch, StaffImport.State.IMPORTED)
    audit.record("staff_imported", request=request, target=batch, changes={"file": batch.file_name, "staff": created})
    return created


def cancel_import(*, request, batch):
    if batch.state == StaffImport.State.PREVIEW:
        _clear(batch, StaffImport.State.CANCELLED)
        audit.record("staff_import_cancelled", request=request, target=batch)


def _clear(batch, state):
    batch.state, batch.rows, batch.finished_at = state, [], timezone.now()
    batch.save(update_fields=["state", "rows", "finished_at", "imported_count", "updated_at"])


def clear_expired():
    """Clear the stored lines of previews older than 24 hours, in every institute (only clears, never reads)."""
    cutoff = timezone.now() - IMPORT_EXPIRY
    return StaffImport.unscoped.filter(state=StaffImport.State.PREVIEW, created_at__lt=cutoff).update(
        state=StaffImport.State.EXPIRED, rows=[], finished_at=timezone.now())


def template_file(fmt):
    example = [[c[2] for c in COLUMNS]]
    return to_csv(COLUMN_NAMES, example) if fmt == "csv" else to_xlsx(COLUMN_NAMES, example, sheet_title="Staff")


def error_report(batch):
    headers = list(batch.headers) + ["errors", "warnings"]
    rows = [[r["raw"].get(h, "") for h in batch.headers] + ["; ".join(r["errors"]), "; ".join(r["warnings"])]
            for r in batch.rows]
    return to_xlsx(headers, rows, sheet_title="Import check")


__all__ = ["ImportFileError", "check_rows", "create_preview", "save_import"]
