"""
Exam conditions and paying back.

- track_exam(): a paid scholarship must sit each exam of its year and class that starts
  ON OR AFTER the (first) payment date. Older exams are only added by hand, with a reason.
- Attendance (apps/exams) moves "Exam not yet taken" to "Took the exam" / "Absent from exam".
- The chairman or head confirms "Must pay back", one student at a time.
- Paying back is recorded with a reference number or a proof document; when the records
  cover the amount, the status becomes "Paid back". Corrections are reversal entries.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.documents import services as document_services
from apps.documents.models import DocumentType
from apps.exams.models import ExamAttendance, Mark
from apps.students.models import Student

from .models import ExamCondition, Repayment, StatusEntry
from .services import NotAllowed
from .status import PAST_ABSENT, ApplicationStatus, ConditionStatus


def record_condition_status(*, request, condition, to_status, reason="", is_correction=False):
    from_status = condition.status
    StatusEntry.objects.create(
        application=condition.application, condition=condition, track=StatusEntry.Track.EXAM,
        from_status=from_status, to_status=to_status, reason=reason, is_correction=is_correction,
        changed_by=request.user,
    )
    condition.status = to_status
    condition.status_changed_at = timezone.now()
    condition.save(update_fields=["status", "status_changed_at", "updated_at"])
    audit.record("scholarship_exam_status_changed", request=request, target=condition.application,
                 changes={"exam_id": condition.exam_id, "from": from_status, "to": to_status, "correction": is_correction})


# --- Which exams a scholarship must sit -------------------------------------------------------


def candidates(exam):
    """(must track, too old) for an exam: paid scholarships of that year and those classes, not yet tracked."""
    from .models import Application

    students = Student.objects.in_classes(exam.classes.all(), year=exam.academic_year)
    apps = (Application.objects.filter(status=ApplicationStatus.PAID, academic_year=exam.academic_year,
                                       scheme__requires_exam=True, student__in=students)
            .exclude(conditions__exam=exam).select_related("student", "scheme"))
    track, older = [], []
    for app in apps:
        first_paid = app.first_paid_on
        (track if first_paid and exam.start_date >= first_paid else older).append(app)
    return track, older


def _start_condition(*, request, application, exam, by_hand=False, reason=""):
    condition = ExamCondition.objects.create(application=application, exam=exam, added_by_hand=by_hand, added_reason=reason)
    StatusEntry.objects.create(
        application=application, condition=condition, track=StatusEntry.Track.EXAM, from_status="",
        to_status=ConditionStatus.EXAM_PENDING, changed_by=request.user,
        reason=reason or _("Must sit the exam %(exam)s") % {"exam": exam.name},
    )
    mark = ExamAttendance.objects.filter(exam=exam, student=application.student).first()
    if mark:  # attendance was entered before the scholarship was tracked
        record_condition_status(request=request, condition=condition, to_status=mark.status,
                                reason=_("From the attendance already entered"))
    return condition


@transaction.atomic
def track_exam(*, request, exam):
    track, older = candidates(exam)
    for application in track:
        _start_condition(request=request, application=application, exam=exam)
    audit.record("scholarship_exam_tracked", request=request, target=exam,
                 changes={"tracked": len(track), "older_not_tracked": len(older)})
    return len(track), older


@transaction.atomic
def add_by_hand(*, request, application, exam, reason):
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    if application.status != ApplicationStatus.PAID:
        raise NotAllowed(_("Only a scholarship with money paid can be tied to an exam."))
    if ExamCondition.objects.filter(application=application, exam=exam).exists():
        raise NotAllowed(_("This exam is already tracked for this scholarship."))
    return _start_condition(request=request, application=application, exam=exam, by_hand=True, reason=reason)


# --- From the exam attendance -----------------------------------------------------------------


def on_attendance_marked(sender, request, exam, marks, correction_reason="", note="", **kwargs):
    """Receiver of apps.exams.signals.attendance_marked."""
    by_student = {m.student_id: m for m in marks}
    conditions = ExamCondition.objects.filter(exam=exam, application__student_id__in=by_student)
    for condition in conditions:
        mark = by_student[condition.application.student_id]
        if condition.status in PAST_ABSENT or condition.status == mark.status or condition.marked_absent_by_hand:
            continue
        if note:  # e.g. absent students added from a later sheet: new information, not a correction
            record_condition_status(request=request, condition=condition, to_status=mark.status, reason=note)
        elif correction_reason:
            record_condition_status(request=request, condition=condition, to_status=mark.status,
                                    reason=_("Attendance corrected: %(reason)s") % {"reason": correction_reason},
                                    is_correction=True)
        else:
            record_condition_status(request=request, condition=condition, to_status=mark.status,
                                    reason=_("From the attendance sheet"))


def refuse_mark_correction(attendance, to_status):
    """Exam guard: a mark can't change once the scholarship has moved past "Absent from exam"."""
    late = ExamCondition.objects.filter(exam=attendance.exam, application__student=attendance.student,
                                        status__in=PAST_ABSENT).first()
    if late:
        return _("This student's scholarship is already at “%(status)s”, so the mark can't change here. "
                 "The chairman or head must first correct the scholarship.") % {"status": late.get_status_display()}
    return None


# --- Must pay back ------------------------------------------------------------------------------


@transaction.atomic
def confirm_repayment_due(*, request, condition, amount, reason=""):
    if condition.status != ConditionStatus.ABSENT:
        raise NotAllowed(_("Only a student marked “Absent from exam” can be asked to pay back."))
    net_paid = condition.application.net_paid
    if amount != net_paid and not reason.strip():
        raise NotAllowed(_("The amount is different from the money paid (%(paid)s). Please write why.") % {
            "paid": net_paid})
    condition.amount_due = amount
    condition.due_confirmed_by = request.user
    condition.due_confirmed_at = timezone.now()
    condition.save(update_fields=["amount_due", "due_confirmed_by", "due_confirmed_at", "updated_at"])
    record_condition_status(request=request, condition=condition, to_status=ConditionStatus.REPAYMENT_DUE,
                            reason=reason or _("Confirmed: absent from the exam"))


@transaction.atomic
def mark_excused(*, request, condition, reason):
    if not condition.application.scheme.allow_excused:
        raise NotAllowed(_("This scheme does not allow “Excused”."))
    if condition.status not in (ConditionStatus.ABSENT, ConditionStatus.EXAM_PENDING):
        raise NotAllowed(_("Only a student who did not take the exam can be excused."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    record_condition_status(request=request, condition=condition, to_status=ConditionStatus.EXCUSED, reason=reason)


def can_mark_absent_by_hand(condition):
    """The exam has started, the student has no attendance mark, and the status is still 'Exam not yet taken'."""
    return (
        condition.status == ConditionStatus.EXAM_PENDING
        and condition.exam.start_date <= timezone.localdate()
        and not ExamAttendance.objects.filter(exam=condition.exam, student=condition.application.student).exists()
    )


@transaction.atomic
def mark_absent_by_hand(*, request, condition, reason):
    """Chairman or head: mark a student without an attendance mark (e.g. who left) as absent, with a reason."""
    if not can_mark_absent_by_hand(condition):
        raise NotAllowed(_("This is only possible after the exam has started, for a student with no attendance mark "
                           "whose status is still “Exam not yet taken”."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    condition.marked_absent_by_hand = True
    condition.save(update_fields=["marked_absent_by_hand", "updated_at"])
    record_condition_status(request=request, condition=condition, to_status=ConditionStatus.ABSENT,
                            reason=_("Marked absent by hand: %(reason)s") % {"reason": reason})
    audit.record("scholarship_marked_absent_by_hand", request=request, target=condition.application,
                 changes={"exam_id": condition.exam_id, "reason": reason[:200]})


def correction_back_to(condition):
    """The status "Correct a mistake" would go back to, or None."""
    if condition.status in (ConditionStatus.REPAYMENT_DUE, ConditionStatus.EXCUSED):
        return ConditionStatus.ABSENT
    if condition.status == ConditionStatus.ABSENT and condition.marked_absent_by_hand:
        return ConditionStatus.EXAM_PENDING
    return None


@transaction.atomic
def correct_condition(*, request, condition, reason):
    """
    Go back one step: "Must pay back" or "Excused" -> "Absent from exam" (only before any paying back),
    or a by-hand "Absent from exam" -> "Exam not yet taken".
    """
    target = correction_back_to(condition)
    if target is None:
        raise NotAllowed(_("There is nothing to correct here."))
    if condition.paid_back > 0:
        raise NotAllowed(_("Paying back is already recorded. Correct those records first."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    if target == ConditionStatus.EXAM_PENDING:
        condition.marked_absent_by_hand = False
        condition.save(update_fields=["marked_absent_by_hand", "updated_at"])
    record_condition_status(request=request, condition=condition, to_status=target, reason=reason, is_correction=True)


# --- Paying back ------------------------------------------------------------------------------------


def proof_type():
    doc_type, _created = DocumentType.objects.get_or_create(
        code="REPAYPROOF",
        defaults={"name": _("Proof of paying back"), "category": "scholarships", "allow_multiple": True},
    )
    return doc_type


def upload_proof(*, request, condition, checked, paid_on):
    version = document_services.upload(
        request=request, student=condition.application.student, document_type=proof_type(), checked=checked,
        title=_("Paying back %(date)s") % {"date": paid_on.strftime("%d-%m-%Y")},
    )
    return version.document


@transaction.atomic
def record_repayment(*, request, condition, amount, paid_on, reference="", proof_document=None):
    if condition.status != ConditionStatus.REPAYMENT_DUE:
        raise NotAllowed(_("Paying back can only be recorded for a student who must pay back."))
    if not reference.strip() and proof_document is None:
        raise NotAllowed(_("Write the receipt or reference number, or add a proof document."))
    if proof_document is not None and proof_document.student_id != condition.application.student_id:
        raise NotAllowed(_("The proof must be a document of this student."))
    if amount > condition.balance:
        raise NotAllowed(_("This is more than is still to be paid back (%(balance)s).") % {"balance": condition.balance})
    repayment = Repayment.objects.create(condition=condition, amount=amount, paid_on=paid_on, reference=reference,
                                         proof_document=proof_document, recorded_by=request.user)
    audit.record("scholarship_repayment_recorded", request=request, target=condition.application,
                 changes={"repayment_id": repayment.pk, "amount": str(amount)})
    if condition.balance <= Decimal("0"):
        record_condition_status(request=request, condition=condition, to_status=ConditionStatus.REPAID,
                                reason=_("Everything was paid back"))
    return repayment


@transaction.atomic
def reverse_repayment(*, request, repayment, reason):
    if repayment.kind != Repayment.Kind.REPAYMENT or hasattr(repayment, "reversed_by"):
        raise NotAllowed(_("This record was already corrected."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    condition = repayment.condition
    Repayment.objects.create(condition=condition, kind=Repayment.Kind.REVERSAL, amount=repayment.amount,
                             paid_on=timezone.localdate(), reference=repayment.reference, reverses=repayment,
                             reason=reason, recorded_by=request.user)
    audit.record("scholarship_repayment_corrected", request=request, target=condition.application,
                 changes={"repayment_id": repayment.pk, "amount": str(repayment.amount), "reason": reason[:200]})
    if condition.status == ConditionStatus.REPAID and condition.balance > 0:
        record_condition_status(request=request, condition=condition, to_status=ConditionStatus.REPAYMENT_DUE,
                                reason=_("A paying-back record was corrected"), is_correction=True)
