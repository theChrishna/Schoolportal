"""
Upload the list of applicants and recipients (Excel or CSV), from the Data tools page.

One line per application. A line creates a new application or moves an existing one
(same student, scheme and year) FORWARD. Moving backward is a problem that blocks saving.
"Money paid" needs the payment columns and creates the payment record.
Check -> preview -> save, like the student import. Rows are kept for 24 hours at most.
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.academics.models import AcademicYear
from apps.core import audit
from apps.core.exports import to_csv, to_xlsx
from apps.students.importer import ImportFileError, _parse_date, read_file
from apps.students.models import Student
from apps.students.services import clean_text
from apps.students.status import StudentStatus

from . import services
from .models import Application, Scheme, ScholarshipImport
from .status import ApplicationStatus, is_forward

EXPIRY = timedelta(hours=24)
COLUMNS = [
    ("admission_number", True, "ARTS-00003"),
    ("scheme_code", True, "POSTMATRIC"),
    ("academic_year", True, "2026-27"),
    ("status", True, "money paid"),
    ("applied_on", False, "01-07-2026"),
    ("amount_sanctioned", False, "12000"),
    ("sanction_reference", False, "SL-123"),
    ("payment_amount", False, "12000"),
    ("payment_date", False, "15-09-2026"),
    ("payment_reference", False, "TXN-456"),
]
REQUIRED = [c[0] for c in COLUMNS if c[1]]

# Words accepted in the "status" column (codes or the plain words, any letter case).
STATUS_WORDS = {
    "applied": ApplicationStatus.APPLIED,
    "under_review": ApplicationStatus.UNDER_REVIEW, "being checked": ApplicationStatus.UNDER_REVIEW,
    "approved": ApplicationStatus.APPROVED,
    "rejected": ApplicationStatus.REJECTED, "not approved": ApplicationStatus.REJECTED,
    "paid": ApplicationStatus.PAID, "money paid": ApplicationStatus.PAID,
}


def _money(value, column, errors):
    text = clean_text(value).replace(",", "").replace("₹", "")
    if not text:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        errors.append(_("%(column)s '%(value)s' is not an amount; write it like 12000 or 12000.50") % {"column": column, "value": value})
        return None
    if amount <= 0 or amount.as_tuple().exponent < -2:
        errors.append(_("%(column)s must be more than zero, with at most 2 digits after the point") % {"column": column})
        return None
    return str(amount.quantize(Decimal("0.01")))


def _date(value, column, errors):
    try:
        d = _parse_date(value)
        return d.isoformat() if d else None
    except ValueError as exc:
        errors.append(f"{column}: {exc}")
        return None


def check_rows(rows):
    students = {s.admission_number: s for s in Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR)}
    schemes = {s.code.upper(): s for s in Scheme.objects.filter(is_active=True)}
    years = {y.name: y for y in AcademicYear.objects.all()}
    results, seen = [], {}
    for line, raw in enumerate(rows, start=2):
        errors, warnings, clean = [], [], {}
        for col in REQUIRED:
            if not clean_text(raw.get(col)):
                errors.append(_("%(column)s is empty; it must be filled in") % {"column": col})
        number = clean_text(raw.get("admission_number"))
        student = students.get(number)
        if number and student is None:
            errors.append(_("No student has the admission number %(number)s") % {"number": number})
        code = clean_text(raw.get("scheme_code")).upper()
        scheme = schemes.get(code)
        if code and scheme is None:
            errors.append(_("No scheme in use has the short code %(code)s") % {"code": code})
        year = clean_text(raw.get("academic_year"))
        year_obj = years.get(year)
        if year and year_obj is None:
            errors.append(_("there is no academic year “%(value)s”. Add it on Data tools → Academic years.") % {"value": year})
        word = clean_text(raw.get("status")).lower()
        status = STATUS_WORDS.get(word)
        if word and status is None:
            errors.append(_("status '%(value)s' must be: applied, being checked, approved, not approved or money paid") % {"value": word})
        clean.update({
            "student_id": student.pk if student else None, "student_name": student.full_name if student else "",
            "admission_number": number, "scheme_id": scheme.pk if scheme else None, "scheme_name": scheme.name if scheme else code,
            "academic_year": year, "year_id": year_obj.pk if year_obj else None, "status": status or "",
            "applied_on": _date(raw.get("applied_on"), "applied_on", errors),
            "amount_sanctioned": _money(raw.get("amount_sanctioned"), "amount_sanctioned", errors),
            "sanction_reference": clean_text(raw.get("sanction_reference"))[:100],
            "payment_amount": _money(raw.get("payment_amount"), "payment_amount", errors),
            "payment_date": _date(raw.get("payment_date"), "payment_date", errors),
            "payment_reference": clean_text(raw.get("payment_reference"))[:100],
            "application_id": None,
        })
        if status == ApplicationStatus.PAID and not (clean["payment_amount"] and clean["payment_date"]):
            errors.append(_("“money paid” needs payment_amount and payment_date"))
        key = (clean["student_id"], clean["scheme_id"], clean["year_id"])
        if all(key):
            if key in seen:
                errors.append(_("the same student, scheme and year is also on line %(line)s") % {"line": seen[key]})
            seen[key] = line
            existing = Application.objects.filter(student_id=key[0], scheme_id=key[1], academic_year_id=key[2]).exclude(
                status=ApplicationStatus.CANCELLED).first()
            if existing and status:
                clean["application_id"] = existing.pk
                if existing.status == status:
                    warnings.append(_("already “%(status)s”; nothing changes") % {"status": existing.get_status_display()})
                elif status == ApplicationStatus.REJECTED and existing.status in (ApplicationStatus.APPLIED, ApplicationStatus.UNDER_REVIEW):
                    pass
                elif not is_forward(existing.status, status):
                    errors.append(_("is already “%(old)s”; the list can only move it forward, not to “%(new)s”") % {
                        "old": existing.get_status_display(), "new": ApplicationStatus(status).label})
        results.append({"row": line, "raw": raw, "clean": clean, "errors": errors, "warnings": warnings})
    return results


def create_preview(*, uploaded, user):
    headers, rows = read_file(uploaded, required=REQUIRED)
    results = check_rows(rows)
    return ScholarshipImport.objects.create(
        uploaded_by=user, file_name=uploaded.name[:255], rows=results, row_count=len(results),
        error_count=sum(1 for r in results if r["errors"]),
    )


class ImportNotAllowed(Exception):
    pass


def is_expired(batch):
    return batch.created_at < timezone.now() - EXPIRY


def save_import(*, request, batch):
    if batch.state == ScholarshipImport.State.PREVIEW and is_expired(batch):
        _finish(batch, ScholarshipImport.State.EXPIRED)
        raise ImportNotAllowed(_("This check is more than 24 hours old. Please upload the file again."))
    return _save(request, batch)


@transaction.atomic
def _save(request, batch):
    batch = ScholarshipImport.objects.select_for_update().get(pk=batch.pk)
    if batch.state != ScholarshipImport.State.PREVIEW:
        raise ImportNotAllowed(_("This file was already saved or cancelled."))
    results = check_rows([r["raw"] for r in batch.rows])  # check again: things may have changed
    if any(r["errors"] for r in results):
        raise ImportNotAllowed(_("Something changed since the check. Please upload the file again."))
    reason = _("From the list %(file)s") % {"file": batch.file_name}
    count = 0
    for r in results:
        c = r["clean"]
        app = Application.objects.filter(pk=c["application_id"]).first() if c["application_id"] else None
        if app is None:
            app = services.create_application(
                request=request, student=Student.objects.get(pk=c["student_id"]), scheme=Scheme.objects.get(pk=c["scheme_id"]),
                academic_year=AcademicYear.objects.get(pk=c["year_id"]), applied_on=date.fromisoformat(c["applied_on"]) if c["applied_on"] else None,
                amount_sanctioned=Decimal(c["amount_sanctioned"]) if c["amount_sanctioned"] else None,
                sanction_reference=c["sanction_reference"])
        target = c["status"]
        if app.status == target:
            continue
        if c["amount_sanctioned"] and not app.amount_sanctioned:
            app.amount_sanctioned = Decimal(c["amount_sanctioned"])
            app.sanction_reference = app.sanction_reference or c["sanction_reference"]
            app.save(update_fields=["amount_sanctioned", "sanction_reference", "updated_at"])
        if target == ApplicationStatus.PAID:
            if app.status != ApplicationStatus.APPROVED:
                services.record_status(request=request, application=app, to_status=ApplicationStatus.APPROVED, reason=reason)
            services.record_payment(request=request, application=app, amount=Decimal(c["payment_amount"]),
                                    paid_on=date.fromisoformat(c["payment_date"]),
                                    reference=c["payment_reference"])
        else:
            services.record_status(request=request, application=app, to_status=target, reason=reason)
        count += 1
    batch.imported_count = count
    _finish(batch, ScholarshipImport.State.IMPORTED)
    audit.record("scholarships_imported", request=request, target=batch, changes={"file": batch.file_name, "lines": count})
    return count


def cancel(*, request, batch):
    if batch.state == ScholarshipImport.State.PREVIEW:
        _finish(batch, ScholarshipImport.State.CANCELLED)


def _finish(batch, state):
    batch.state = state
    batch.rows = []
    batch.finished_at = timezone.now()
    batch.save(update_fields=["state", "rows", "finished_at", "imported_count", "updated_at"])


def clear_expired():
    cutoff = timezone.now() - EXPIRY
    return ScholarshipImport.unscoped.filter(state=ScholarshipImport.State.PREVIEW, created_at__lt=cutoff).update(
        state=ScholarshipImport.State.EXPIRED, rows=[], finished_at=timezone.now())


def template_file(fmt):
    headers = [c[0] for c in COLUMNS]
    example = [[c[2] for c in COLUMNS]]
    return to_csv(headers, example) if fmt == "csv" else to_xlsx(headers, example, sheet_title="Scholarships")
