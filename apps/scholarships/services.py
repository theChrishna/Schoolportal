"""
Every scholarship status change and money record goes through here, so the rules
(forward only, reasons, corrections by reversal) and the history are in one place.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.documents import services as document_services
from apps.documents.models import DocumentType, StudentDocument

from .models import Application, Payment, StatusEntry
from .status import INACTIVE, PAYMENT_ALLOWED, REASON_REQUIRED, ApplicationStatus, manual_next


class NotAllowed(Exception):
    pass


# --- Status history ----------------------------------------------------------------


def record_status(*, request, application, to_status, reason="", is_correction=False):
    from_status = application.status
    StatusEntry.objects.create(
        application=application,
        track=StatusEntry.Track.APPLICATION,
        from_status=from_status,
        to_status=to_status,
        reason=reason,
        is_correction=is_correction,
        changed_by=request.user,
    )
    application.status = to_status
    application.status_changed_at = timezone.now()
    application.save(update_fields=["status", "status_changed_at", "updated_at"])
    audit.record("scholarship_status_changed", request=request, target=application,
                 changes={"from": from_status, "to": to_status, "correction": is_correction})


@transaction.atomic
def create_application(*, request, student, scheme, academic_year, applied_on=None,
                       amount_sanctioned=None, sanction_reference=""):
    application = Application.objects.create(
        student=student, scheme=scheme, academic_year=academic_year, applied_on=applied_on,
        amount_sanctioned=amount_sanctioned, sanction_reference=sanction_reference,
    )
    StatusEntry.objects.create(application=application, from_status="", to_status=ApplicationStatus.APPLIED,
                               reason=_("Application added"), changed_by=request.user)
    audit.record("scholarship_application_created", request=request, target=application)
    return application


@transaction.atomic
def change_status(*, request, application, to_status, reason="", amount_sanctioned=None, sanction_reference=None):
    if to_status not in manual_next(application.status):
        raise NotAllowed(_("This change is not allowed from the status “%(status)s”.") % {
            "status": application.get_status_display()})
    if to_status in REASON_REQUIRED and not reason.strip():
        raise NotAllowed(_("Please write why."))
    if to_status == ApplicationStatus.APPROVED:
        if application.scheme.undertaking_blocks_approval and not application.undertaking_checked:
            raise NotAllowed(_("This scheme needs a signed undertaking that has been checked before approval. "
                               "Add it on this page, mark it as checked on the Documents tab, then approve."))
        fields = []
        if amount_sanctioned is not None:
            application.amount_sanctioned = amount_sanctioned
            fields.append("amount_sanctioned")
        if sanction_reference:
            application.sanction_reference = sanction_reference
            fields.append("sanction_reference")
        if fields:
            application.save(update_fields=fields + ["updated_at"])
    record_status(request=request, application=application, to_status=to_status, reason=reason)


def correction_target(application):
    """The status a correction would go back to, or None if there is nothing to correct."""
    if application.status == ApplicationStatus.PAID:
        return None  # corrected by reversing the payment records instead
    last = application.status_entries.filter(
        track=StatusEntry.Track.APPLICATION, to_status=application.status
    ).order_by("-changed_at", "-id").first()
    return last.from_status if last and last.from_status else None


@transaction.atomic
def correct_status(*, request, application, reason):
    target = correction_target(application)
    if target is None:
        raise NotAllowed(_("There is no earlier status to go back to."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    record_status(request=request, application=application, to_status=target, reason=reason, is_correction=True)


# --- Payment records -----------------------------------------------------------------


@transaction.atomic
def record_payment(*, request, application, amount, paid_on, reference="", route=Payment.Route.UNKNOWN):
    if application.status not in PAYMENT_ALLOWED:
        raise NotAllowed(_("A payment can only be recorded after the scholarship is approved."))
    payment = Payment.objects.create(application=application, amount=amount, paid_on=paid_on,
                                     reference=reference, route=route, recorded_by=request.user)
    audit.record("scholarship_payment_recorded", request=request, target=application,
                 changes={"payment_id": payment.pk, "amount": str(amount), "paid_on": str(paid_on)})
    if application.status == ApplicationStatus.APPROVED:
        record_status(request=request, application=application, to_status=ApplicationStatus.PAID,
                      reason=_("Payment record added"))
    return payment


@transaction.atomic
def reverse_payment(*, request, payment, reason):
    if payment.kind != Payment.Kind.PAYMENT or hasattr(payment, "reversed_by"):
        raise NotAllowed(_("This payment record was already corrected."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    application = payment.application
    reversal = Payment.objects.create(
        application=application, kind=Payment.Kind.REVERSAL, amount=payment.amount,
        paid_on=timezone.localdate(), reference=payment.reference, route=payment.route,
        reverses=payment, reason=reason, recorded_by=request.user,
    )
    audit.record("scholarship_payment_corrected", request=request, target=application,
                 changes={"payment_id": payment.pk, "amount": str(payment.amount), "reason": reason[:200]})
    if application.status == ApplicationStatus.PAID and application.net_paid <= Decimal("0"):
        record_status(request=request, application=application, to_status=ApplicationStatus.APPROVED,
                      reason=_("All payment records were corrected"), is_correction=True)
    return reversal


# --- Signed undertaking --------------------------------------------------------------


def undertaking_type():
    """The 'Signed undertaking' kind of document (several per student, one per scholarship)."""
    doc_type, _created = DocumentType.objects.get_or_create(
        code="UNDERTAKING",
        defaults={"name": _("Signed undertaking"), "category": "scholarships", "allow_multiple": True,
                  "guidance": _("Signed by the guardian when the scholarship is given.")},
    )
    return doc_type


def student_undertakings(application):
    return StudentDocument.objects.filter(student=application.student, document_type__code="UNDERTAKING")


@transaction.atomic
def link_undertaking(*, request, application, document):
    if document.student_id != application.student_id or document.document_type.code != "UNDERTAKING":
        raise NotAllowed(_("Choose a signed undertaking of this student."))
    application.undertaking = document
    application.save(update_fields=["undertaking", "updated_at"])
    audit.record("scholarship_undertaking_linked", request=request, target=application,
                 changes={"document_id": document.pk})


def upload_undertaking(*, request, application, checked):
    version = document_services.upload(
        request=request, student=application.student, document_type=undertaking_type(), checked=checked,
        title=f"{application.scheme.code} {application.academic_year}",
    )
    link_undertaking(request=request, application=application, document=version.document)
    return version


# --- Rules used by other parts of the portal --------------------------------------------


def has_active_scholarship(student):
    return Application.objects.filter(student=student).exclude(status__in=INACTIVE).exists()


def refuse_added_by_mistake(student, to_status):
    """Study-status guard: a student with an active scholarship can't be marked 'Added by mistake'."""
    if to_status == "entered_in_error" and has_active_scholarship(student):
        return _("This student has a scholarship that is not cancelled. Cancel the scholarship first, "
                 "then mark the student as added by mistake.")
    return None
