"""
Exam attendance from the paper sheet.

The staff member types only the admission numbers of the students marked ABSENT.
check_absent() shows who they are; nothing is saved until save_entry() after the
person confirms. Then everyone else studying in those classes is marked as appeared.
"""

import re
from dataclasses import dataclass, field

from django.db import transaction
from django.utils.translation import gettext as _

from apps.core import audit
from apps.documents import storage
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import AttendanceChange, AttendanceEntry, AttendanceSheet, ExamAttendance, Mark
from .signals import CORRECTION_GUARDS, attendance_marked


class NotAllowed(Exception):
    pass


def classes_entered(exam):
    done = set()
    for names in exam.entries.values_list("class_names", flat=True):
        done |= set(names)
    return done


def students_in(exam, class_names):
    """Students whose class in the exam's academic year is one of `class_names` (any study status)."""
    return Student.objects.filter(
        enrolments__year=exam.academic_year, enrolments__ended_at__isnull=True,
        enrolments__school_class__name__in=class_names,
    ).distinct()


def class_in_year(student, exam):
    enrolment = student.enrolments.filter(year=exam.academic_year, ended_at__isnull=True).select_related("school_class").first()
    return enrolment.school_class.name if enrolment else ""


def classes_left(exam):
    done = classes_entered(exam)
    return [c for c in exam.class_names if c not in done]


@dataclass
class AbsentCheck:
    absent: list = field(default_factory=list)       # Students found
    errors: list = field(default_factory=list)       # problems that block saving
    warnings: list = field(default_factory=list)
    appeared_count: int = 0
    numbers: list = field(default_factory=list)      # cleaned admission numbers

    @property
    def ok(self):
        return not self.errors


def split_numbers(text):
    return [n for n in re.split(r"[\s,;]+", text or "") if n]


def check_absent(exam, class_names, text):
    """Who is absent, who will be marked as appeared, and any problems. Saves nothing."""
    result = AbsentCheck()
    seen = set()
    for number in split_numbers(text):
        if number in seen:
            result.warnings.append(_("%(number)s was typed twice; it counts once.") % {"number": number})
            continue
        seen.add(number)
        student = Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).filter(admission_number=number).first()
        if student is None:
            result.errors.append(_("No student has the admission number %(number)s. Check it on the sheet.") % {"number": number})
        elif class_in_year(student, exam) not in class_names:
            result.errors.append(_("%(number)s is %(name)s of class %(class)s, which is not one of the classes on this sheet.") % {
                "number": number, "name": student.full_name, "class": class_in_year(student, exam) or _("(no class)")})
        else:
            result.absent.append(student)
            result.numbers.append(number)
    absent_ids = {s.pk for s in result.absent}
    result.appeared_count = students_in(exam, class_names).filter(status=StudentStatus.ACTIVE).exclude(pk__in=absent_ids).count()
    already = bool(set(class_names) & classes_entered(exam))
    if already:
        result.errors.append(_("Attendance for one of these classes was already entered. To change one student, use “Correct a mark”."))
    return result


@transaction.atomic
def save_entry(*, request, exam, class_names, absent_text, sheet=None):
    """Save the attendance for the classes on one sheet: the typed ones absent, everyone else appeared."""
    check = check_absent(exam, class_names, absent_text)
    if not check.ok:
        raise NotAllowed(check.errors[0])
    absent_ids = {s.pk for s in check.absent}
    appeared = students_in(exam, class_names).filter(status=StudentStatus.ACTIVE).exclude(pk__in=absent_ids)
    entry = AttendanceEntry.objects.create(
        exam=exam, class_names=list(class_names), sheet=sheet, entered_by=request.user,
        absent_count=len(absent_ids), appeared_count=appeared.count(),
    )
    marks = [ExamAttendance.objects.create(exam=exam, student=s, status=Mark.ABSENT, entry=entry) for s in check.absent]
    marks += [ExamAttendance.objects.create(exam=exam, student=s, status=Mark.APPEARED, entry=entry) for s in appeared]
    audit.record("exam_attendance_entered", request=request, target=exam,
                 changes={"classes": list(class_names), "absent": entry.absent_count,
                          "appeared": entry.appeared_count, "sheet_id": sheet.pk if sheet else None})
    attendance_marked.send(sender=ExamAttendance, request=request, exam=exam, marks=marks, correction_reason="")
    return entry


@transaction.atomic
def correct_mark(*, request, attendance, to_status, reason):
    if to_status == attendance.status:
        raise NotAllowed(_("This student is already marked like that."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    for guard in CORRECTION_GUARDS:
        message = guard(attendance, to_status)
        if message:
            raise NotAllowed(message)
    AttendanceChange.objects.create(attendance=attendance, from_status=attendance.status, to_status=to_status,
                                    reason=reason, changed_by=request.user)
    from_status = attendance.status
    attendance.status = to_status
    attendance.save(update_fields=["status", "updated_at"])
    audit.record("exam_attendance_corrected", request=request, target=attendance.exam,
                 changes={"student_id": attendance.student_id, "from": from_status, "to": to_status, "reason": reason[:200]})
    attendance_marked.send(sender=ExamAttendance, request=request, exam=attendance.exam, marks=[attendance],
                           correction_reason=reason)


def upload_sheet(*, request, exam, checked, title=""):
    key = storage.new_key(request.tenant.institute.pk, checked.kind, prefix="sheets")
    storage.put(key, checked.data, checked.content_type, f"attendance-sheet-{exam.pk}.{checked.kind}")
    try:
        sheet = AttendanceSheet.objects.create(
            exam=exam, title=title, storage_key=key, original_name=checked.original_name,
            content_type=checked.content_type, size=checked.size, sha256=checked.sha256, uploaded_by=request.user,
        )
    except Exception:
        storage.delete(key)
        raise
    audit.record("attendance_sheet_uploaded", request=request, target=exam, changes={"sheet_id": sheet.pk})
    return sheet


def open_sheet_link(*, request, sheet):
    audit.record("attendance_sheet_opened", request=request, target=sheet.exam, changes={"sheet_id": sheet.pk})
    return storage.signed_link(sheet.storage_key, sheet.content_type, f"attendance-sheet-{sheet.pk}.{sheet.extension}")


# --- Another sheet for classes already entered ---------------------------------------------
# Rule (open question in docs/scholarships.md): an absence on ANY day or paper counts as
# "Absent from exam". So a later sheet for the same class only ADDS absent students; it
# never marks anyone as having taken the exam.


@dataclass
class MoreAbsentCheck:
    changes: list = field(default_factory=list)  # (student, current mark label or None)
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors and bool(self.changes)


def check_more_absent(exam, class_names, text):
    """Who will become absent from this other sheet, and any problems. Saves nothing."""
    result = MoreAbsentCheck()
    entered = classes_entered(exam)
    for name in class_names:
        if name not in entered:
            result.errors.append(_("Attendance for %(class)s is not entered yet. Use “Enter attendance from a sheet” first.") % {"class": name})
    seen = set()
    for number in split_numbers(text):
        if number in seen:
            continue
        seen.add(number)
        student = Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).filter(admission_number=number).first()
        if student is None:
            result.errors.append(_("No student has the admission number %(number)s. Check it on the sheet.") % {"number": number})
            continue
        if class_in_year(student, exam) not in class_names:
            result.errors.append(_("%(number)s is %(name)s of class %(class)s, which is not one of the classes on this sheet.") % {
                "number": number, "name": student.full_name, "class": class_in_year(student, exam) or _("(no class)")})
            continue
        mark = ExamAttendance.objects.filter(exam=exam, student=student).first()
        if mark and mark.status == Mark.ABSENT:
            result.notes.append(_("%(name)s (%(number)s) is already marked absent; nothing changes.") % {
                "name": student.full_name, "number": number})
            continue
        if mark:
            for guard in CORRECTION_GUARDS:
                message = guard(mark, Mark.ABSENT)
                if message:
                    result.errors.append(f"{student.full_name} ({number}): {message}")
                    break
            else:
                result.changes.append((student, mark.get_status_display()))
        else:
            result.changes.append((student, None))
    if not split_numbers(text):
        result.errors.append(_("Type the admission numbers of the students marked absent on this sheet."))
    return result


def sheet_label(sheet, sheet_name):
    return str(sheet) if sheet else sheet_name


@transaction.atomic
def save_more_absent(*, request, exam, class_names, absent_text, sheet=None, sheet_name=""):
    check = check_more_absent(exam, class_names, absent_text)
    if not check.ok:
        raise NotAllowed((check.errors or [_("Nobody new is marked absent on this sheet.")])[0])
    label = sheet_label(sheet, sheet_name)
    reason = _("From the sheet “%(sheet)s”") % {"sheet": label}
    entry = AttendanceEntry.objects.create(
        exam=exam, kind=AttendanceEntry.Kind.MORE_ABSENT, class_names=list(class_names), sheet=sheet,
        sheet_name=sheet_name, entered_by=request.user, absent_count=len(check.changes), appeared_count=0,
    )
    marks = []
    for student, _current in check.changes:
        mark = ExamAttendance.objects.filter(exam=exam, student=student).first()
        if mark:
            AttendanceChange.objects.create(attendance=mark, from_status=mark.status, to_status=Mark.ABSENT,
                                            reason=reason, changed_by=request.user)
            mark.status = Mark.ABSENT
            mark.save(update_fields=["status", "updated_at"])
        else:
            mark = ExamAttendance.objects.create(exam=exam, student=student, status=Mark.ABSENT, entry=entry)
        marks.append(mark)
    audit.record("exam_absent_added_from_sheet", request=request, target=exam,
                 changes={"classes": list(class_names), "absent_added": len(marks), "sheet": label})
    attendance_marked.send(sender=ExamAttendance, request=request, exam=exam, marks=marks, correction_reason="",
                           note=reason)
    return entry
