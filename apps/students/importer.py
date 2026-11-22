"""
Bulk import of students from Excel (.xlsx) or CSV.

Flow: read_file() -> check_rows() -> StudentImport (preview) -> save_import().
Only new students are created. Every row must pass before anything is saved,
and saving is all-or-nothing.
"""

import csv
import io
from datetime import date, datetime, timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from openpyxl import load_workbook

from apps.core import audit
from apps.core.exports import to_csv, to_xlsx

from apps.academics.models import SchoolClass, Section
from apps.academics.services import current_year, enrol, require_current_year

from .models import Gender, Relation, Student, StudentImport
from .services import clean_text, find_or_create_guardian, link_guardian, normalize_phone
from .status import INITIAL_STATUSES, StudentStatus

MAX_ROWS = 10_000
IMPORT_EXPIRY = timedelta(hours=24)

# (column, required, example) — the order of the template file.
COLUMNS = [
    ("admission_number", True, "2025-001"),
    ("full_name", True, "Asha Kumari"),
    ("class", True, "BA Year 1"),
    ("section", False, "A"),
    ("date_of_birth", False, "15-08-2007"),
    ("gender", False, "female"),
    ("admission_date", False, "01-07-2025"),
    ("phone", False, "9876543210"),
    ("address", False, "12 Fake Street, Demo Town"),
    ("status", False, "active"),
    ("guardian1_name", False, "Ramesh Kumar"),
    ("guardian1_relation", False, "father"),
    ("guardian1_phone", False, "9812345678"),
    ("guardian2_name", False, ""),
    ("guardian2_relation", False, ""),
    ("guardian2_phone", False, ""),
]
COLUMN_NAMES = [c[0] for c in COLUMNS]
REQUIRED = [c[0] for c in COLUMNS if c[1]]

GENDERS = {"m": Gender.MALE, "male": Gender.MALE, "f": Gender.FEMALE, "female": Gender.FEMALE,
           "o": Gender.OTHER, "other": Gender.OTHER}
RELATIONS = {r.value: r for r in Relation} | {"guardian": Relation.GUARDIAN, "": Relation.GUARDIAN}
STATUSES = {s.value: s for s in INITIAL_STATUSES} | {"": StudentStatus.ACTIVE}
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d")


class ImportFileError(Exception):
    """The file as a whole can't be used (wrong type, missing columns, too many rows)."""


# --- Reading ------------------------------------------------------------------


def _header_key(value):
    return clean_text(value).lower().replace(" ", "_")


def _cell_to_json(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_file(uploaded, required=None):
    """
    Return (headers, rows) where rows are dicts of plain strings keyed by header.
    Shared by every Excel/CSV upload; `required` lists the columns that must be present.
    """
    required = REQUIRED if required is None else required
    name = uploaded.name.lower()
    if name.endswith(".xlsx"):
        try:
            wb = load_workbook(uploaded, read_only=True, data_only=True)
        except Exception:
            raise ImportFileError(_("This file could not be opened as an Excel file. Open it in Excel, save it again as .xlsx, and upload it."))
        ws = wb.worksheets[0]
        raw_rows = ([_cell_to_json(v) for v in row] for row in ws.iter_rows(values_only=True))
    elif name.endswith(".csv"):
        data = uploaded.read()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")  # older Excel "CSV" saves
        raw_rows = ([v.strip() for v in row] for row in csv.reader(io.StringIO(text)))
    else:
        raise ImportFileError(_("Choose an Excel file (.xlsx) or a CSV file."))

    try:
        header = next(raw_rows)
    except StopIteration:
        raise ImportFileError(_("The file is empty. Fill it in and upload it again."))
    headers = [_header_key(h) for h in header]
    missing = [c for c in required if c not in headers]
    if missing:
        raise ImportFileError(
            _("These columns are missing: %(columns)s. Start from the empty file and keep its first line as it is.") % {"columns": ", ".join(missing)}
        )

    rows = []
    for values in raw_rows:
        if not any(values):
            continue  # skip blank lines
        rows.append({h: (values[i] if i < len(values) else "") for i, h in enumerate(headers) if h})
        if len(rows) > MAX_ROWS:
            raise ImportFileError(_("The file has more than %(max)s lines. Split it into smaller files.") % {"max": f"{MAX_ROWS:,}"})
    if not rows:
        raise ImportFileError(_("The file has the column names but nothing else. Fill it in and upload it again."))
    return [h for h in headers if h], rows


# --- Checking -----------------------------------------------------------------


def _parse_date(value):
    value = clean_text(value)
    if not value:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(_("'%(value)s' is not a date. Write it as DD-MM-YYYY, for example 05-08-2007.") % {"value": value})


def _check_row(raw):
    """Return (clean, errors, warnings) for one row."""
    errors, warnings = [], []
    clean = {}

    for col in REQUIRED:
        if not clean_text(raw.get(col)):
            errors.append(_("%(column)s is empty; it must be filled in") % {"column": col})

    clean["admission_number"] = clean_text(raw.get("admission_number"))
    clean["full_name"] = clean_text(raw.get("full_name"))
    clean["class_name"] = clean_text(raw.get("class"))
    clean["section"] = clean_text(raw.get("section"))
    clean["address"] = clean_text(raw.get("address"))
    for field, limit in (("admission_number", 50), ("full_name", 200), ("class_name", 50), ("section", 20)):
        if len(clean[field]) > limit:
            errors.append(_("%(column)s is too long (at most %(limit)s letters)") % {"column": field, "limit": limit})

    for field in ("date_of_birth", "admission_date"):
        try:
            parsed = _parse_date(raw.get(field))
            clean[field] = parsed.isoformat() if parsed else None
            if parsed and parsed > timezone.localdate():
                errors.append(_("%(column)s is a date in the future") % {"column": field})
        except ValueError as exc:
            errors.append(f"{field}: {exc}")
            clean[field] = None
    if not clean.get("date_of_birth") and not any(e.startswith("date_of_birth") for e in errors):
        warnings.append(_("date of birth is empty"))

    gender = clean_text(raw.get("gender")).lower()
    if gender and gender not in GENDERS:
        errors.append(_("gender '%(value)s' must be male, female or other") % {"value": raw.get("gender")})
    clean["gender"] = GENDERS.get(gender, "")

    status = clean_text(raw.get("status")).lower()
    if status not in STATUSES:
        errors.append(_("status '%(value)s' must be active, left or alumni") % {"value": raw.get("status")})
    clean["status"] = STATUSES.get(status, StudentStatus.ACTIVE)

    try:
        clean["phone"] = normalize_phone(raw.get("phone"))
    except ValueError as exc:
        errors.append(f"phone: {exc}")
        clean["phone"] = ""

    clean["guardians"] = []
    for n in (1, 2):
        name = clean_text(raw.get(f"guardian{n}_name"))
        relation = clean_text(raw.get(f"guardian{n}_relation")).lower()
        phone_raw = raw.get(f"guardian{n}_phone")
        if not (name or relation or clean_text(phone_raw)):
            continue
        if not name:
            errors.append(_("guardian%(n)s_name is empty, but other guardian%(n)s columns are filled") % {"n": n})
        if relation not in RELATIONS:
            errors.append(_("guardian%(n)s_relation '%(value)s' must be father, mother, guardian or other") % {"n": n, "value": relation})
        try:
            phone = normalize_phone(phone_raw)
            if not phone:
                errors.append(_("guardian%(n)s_phone is empty; a phone number is needed") % {"n": n})
        except ValueError as exc:
            errors.append(f"guardian{n}_phone: {exc}")
            phone = ""
        clean["guardians"].append(
            {"full_name": name, "relation": RELATIONS.get(relation, Relation.GUARDIAN), "phone": phone}
        )
    if not clean["guardians"]:
        warnings.append(_("no parent or guardian given"))
    return clean, errors, warnings


def check_rows(rows):
    """Check every row; also catch duplicate admission numbers in the file and in the institute."""
    results = []
    seen = {}
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        clean, errors, warnings = _check_row(raw)
        number = clean["admission_number"]
        if number:
            if number in seen:
                errors.append(_("admission number %(number)s is used twice in the file (also on line %(line)s)") % {"number": number, "line": seen[number]})
            else:
                seen[number] = i
        results.append({"row": i, "raw": raw, "clean": clean, "errors": errors, "warnings": warnings})

    existing = _existing_numbers(seen.keys())
    classes = {c.name.lower(): c for c in SchoolClass.objects.filter(is_active=True)}
    sections = {(s.school_class_id, s.name.lower()) for s in Section.objects.all()}
    new_sections = set()
    for r in results:
        c = r["clean"]
        if c["admission_number"] in existing:
            r["errors"].append(_("admission number %(number)s already belongs to a student of this institute") % {"number": c["admission_number"]})
        school_class = classes.get(c["class_name"].lower())
        if c["class_name"] and school_class is None:
            r["errors"].append(_("there is no class named “%(name)s”. Add it on Data tools → Classes and sections, "
                                 "or use the exact name of an existing class.") % {"name": c["class_name"]})
        elif school_class is not None:
            c["class_name"] = school_class.name
            key = (school_class.pk, c["section"].lower())
            if c["section"] and key not in sections and key not in new_sections:
                new_sections.add(key)
                r["warnings"].append(_("section %(section)s will be added to class %(class)s") % {
                    "section": c["section"], "class": school_class.name})
    return results


def _existing_numbers(numbers):
    numbers = list(numbers)
    found = set()
    for start in range(0, len(numbers), 1000):
        found |= set(
            Student.objects.filter(admission_number__in=numbers[start:start + 1000])
            .exclude(status=StudentStatus.ENTERED_IN_ERROR)
            .values_list("admission_number", flat=True)
        )
    return found


def create_preview(*, uploaded, user):
    """Read and check a file, and store the result for preview. Raises ImportFileError."""
    if current_year() is None:
        raise ImportFileError(_("There is no current academic year yet. The chairman or head sets it on "
                                "Data tools → Academic years."))
    headers, rows = read_file(uploaded)
    results = check_rows(rows)
    return StudentImport.objects.create(
        uploaded_by=user,
        file_name=uploaded.name[:255],
        headers=headers,
        rows=results,
        row_count=len(results),
        error_count=sum(1 for r in results if r["errors"]),
        warning_count=sum(1 for r in results if r["warnings"] and not r["errors"]),
    )


# --- Saving -------------------------------------------------------------------


def is_expired(batch):
    return batch.created_at < timezone.now() - IMPORT_EXPIRY


class ImportNotAllowed(Exception):
    pass


def save_import(*, request, batch):
    """Create all students and guardians of a checked import. All or nothing."""
    if batch.state == StudentImport.State.PREVIEW and is_expired(batch):
        # Cleared outside the saving transaction, so the clearing is kept.
        _clear(batch, StudentImport.State.EXPIRED)
        raise ImportNotAllowed(_("This check is more than 24 hours old. Please upload the file again."))
    return _save_import(request, batch)


@transaction.atomic
def _save_import(request, batch):
    batch = type(batch).objects.select_for_update().get(pk=batch.pk)
    if batch.state != StudentImport.State.PREVIEW:
        raise ImportNotAllowed(_("This file was already saved or cancelled."))
    if batch.error_count:
        raise ImportNotAllowed(_("Fix the problems in the file and upload it again."))

    # Re-check numbers in case someone added a student since the preview.
    clash = _existing_numbers(r["clean"]["admission_number"] for r in batch.rows)
    if clash:
        raise ImportNotAllowed(
            _("Since the check, someone added students with some of these admission numbers (for example %(number)s). Please upload the file again.") % {"number": sorted(clash)[0]}
        )

    created, guardian_count = create_students([r["clean"] for r in batch.rows])

    batch.imported_count = created
    _clear(batch, StudentImport.State.IMPORTED)
    audit.record(
        "students_imported",
        request=request,
        target=batch,
        changes={"file": batch.file_name, "students": created, "guardians_used": guardian_count},
    )
    return created


def create_students(clean_rows):
    """Create students and their guardians from checked rows (in the current institute)."""
    guardians = {}  # (name lower, phone) -> Guardian, so siblings share one record
    created = 0
    year = require_current_year()
    classes = {c.name.lower(): c for c in SchoolClass.objects.all()}
    for c in clean_rows:
        school_class = classes[c["class_name"].lower()]
        section = None
        if c["section"]:
            section = Section.objects.filter(school_class=school_class, name__iexact=c["section"]).first() or \
                Section.objects.create(school_class=school_class, name=c["section"])
        student = Student.objects.create(
            admission_number=c["admission_number"],
            full_name=c["full_name"],
            date_of_birth=c["date_of_birth"],
            admission_date=c["admission_date"],
            gender=c["gender"],
            phone=c["phone"],
            address=c["address"],
            status=c["status"],
        )
        for g in c["guardians"]:
            key = (g["full_name"].lower(), g["phone"])
            if key not in guardians:
                guardians[key], _created = find_or_create_guardian(full_name=g["full_name"], phone=g["phone"])
            link_guardian(student, guardians[key], g["relation"])
        enrol(student=student, year=year, school_class=school_class, section=section)
        created += 1
    return created, len(guardians)


def cancel_import(*, request, batch):
    if batch.state == StudentImport.State.PREVIEW:
        _clear(batch, StudentImport.State.CANCELLED)
        audit.record("student_import_cancelled", request=request, target=batch)


def _clear(batch, state):
    """Finish an import: drop the stored rows (personal data), keep the counts."""
    batch.state = state
    batch.rows = []
    batch.finished_at = timezone.now()
    batch.save(update_fields=["state", "rows", "finished_at", "imported_count", "updated_at"])


def clear_expired_imports():
    """
    Clear stored rows of previews older than IMPORT_EXPIRY, in every institute.

    There is no scheduler yet, so this runs whenever someone opens the import page,
    and can be run by hand with `manage.py clear_expired_imports`.
    Deliberately uses `unscoped`: it only clears rows, never reads them.
    """
    cutoff = timezone.now() - IMPORT_EXPIRY
    return StudentImport.unscoped.filter(state=StudentImport.State.PREVIEW, created_at__lt=cutoff).update(
        state=StudentImport.State.EXPIRED, rows=[], finished_at=timezone.now()
    )


# --- Files for download (always through apps.core.exports) --------------------


def template_file(fmt):
    headers = COLUMN_NAMES
    example = [[c[2] for c in COLUMNS]]
    if fmt == "csv":
        return to_csv(headers, example)
    return to_xlsx(headers, example, sheet_title="Students")


def error_report(batch):
    """The uploaded rows with 'errors' and 'warnings' columns added, as .xlsx bytes."""
    headers = list(batch.headers) + ["errors", "warnings"]
    rows = [
        [r["raw"].get(h, "") for h in batch.headers] + ["; ".join(r["errors"]), "; ".join(r["warnings"])]
        for r in batch.rows
    ]
    return to_xlsx(headers, rows, sheet_title="Import check")
