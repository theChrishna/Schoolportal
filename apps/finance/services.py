"""
Fee payments, allocations, receipts and the ledger. Every write goes through here (with the activity log).

Rules (agreed for step 8):
- Lines are paid oldest first (previous years first); the person may choose other lines.
- Money above what the student owes is refused.
- Cash: today only, and less than settings.CASH_LIMIT_PER_DAY from one student in one day.
  Cheque, DD and bank payments: up to settings.PAYMENT_BACKDATE_DAYS back, never in the future.
- A cheque or DD lowers what is owed when received; it waits in "Cheques and DDs waiting to clear".
- Receipt numbers run per institute and financial year (April to March), with no gaps.
"""

import datetime
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit
from apps.core.templatetags.display import inr
from apps.fees.accounts import open_lines
from apps.students.models import Student

from .models import Allocation, LedgerEntry, MoneyAccount, Payment, Receipt, ReceiptCounter, ReceiptPrint

ZERO = Decimal(0)


class NotAllowed(Exception):
    pass


# --- Money accounts ----------------------------------------------------------------------------------------------


def system_account(kind):
    """The institute's "Cash in hand" or "Cheques and DDs waiting to clear" account (made when first needed)."""
    names = {MoneyAccount.Kind.CASH: _("Cash in hand"), MoneyAccount.Kind.CHEQUES: _("Cheques and DDs waiting to clear")}
    account = MoneyAccount.objects.filter(kind=kind).first()
    return account or MoneyAccount.objects.create(kind=kind, name=names[kind])


def balance(account):
    return account.entries.aggregate(t=Sum("amount"))["t"] or ZERO


# --- Financial year and receipt numbers ---------------------------------------------------------------------------


def financial_year(day):
    """April to March: 15-05-2026 -> "2026-27", 15-02-2027 -> "2026-27"."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def next_receipt_number(institute, year_label):
    """Takes the next number with the counter row locked, so two saves never get the same number."""
    counter, _new = ReceiptCounter.objects.get_or_create(financial_year=year_label)
    counter = ReceiptCounter.objects.select_for_update().get(pk=counter.pk)
    counter.last_number += 1
    counter.save(update_fields=["last_number", "updated_at"])
    return counter.last_number, f"{institute.code}/{year_label}/{counter.last_number:05d}"


def still_owed(student):
    return sum((line["owed"] for line in open_lines(student)), ZERO)


# --- Allocation ----------------------------------------------------------------------------------------------------


def oldest_first(lines, amount):
    """[(line, part)] paying the lines in order until the amount is used up."""
    out, left = [], amount
    for line in lines:
        if left <= 0:
            break
        part = min(line["owed"], left)
        out.append((line, part))
        left -= part
    return out


def line_key(line):
    return str(line["charge_id"])


def cash_today(student, day):
    return (Payment.objects.filter(student=student, kind=Payment.Kind.CASH, received_on=day)
            .exclude(status=Payment.Status.CANCELLED).aggregate(t=Sum("amount"))["t"] or ZERO)


BANK_KINDS = (Payment.Kind.BANK_TRANSFER, Payment.Kind.UPI)


def check_payment(*, student, amount, kind, received_on, chosen=None, cheque_number="", cheque_date=None,
                  bank_name="", account=None, reference="", today=None):
    """
    Works out what a payment pays. Saves nothing.
    chosen: {charge id (str): amount} when the person chose the lines; otherwise oldest first.
    Returns (plan, errors). plan: {"parts": [(line, amount)], "owed": total owed, "after": owed after this}.
    """
    today = today or timezone.localdate()
    errors = []
    lines = open_lines(student, today)
    owed = sum((line["owed"] for line in lines), ZERO)
    if amount is None or amount <= 0:
        errors.append(_("Write the amount received."))
        amount = ZERO
    elif not lines:
        errors.append(_("This student owes nothing, so there is nothing to pay."))
    elif amount > owed:
        errors.append(_("This is more than the student owes (%(owed)s). Write %(owed)s or less.") % {"owed": inr(owed)})
    if received_on is None:
        errors.append(_("Write the date the money was received."))
    elif received_on > today:
        errors.append(_("The date received cannot be in the future."))
    elif kind == Payment.Kind.CASH and received_on != today:
        errors.append(_("Cash can only be entered on the day it is received (today)."))
    elif received_on < today - datetime.timedelta(days=settings.PAYMENT_BACKDATE_DAYS):
        errors.append(_("The date received can be at most %(days)s days ago.") % {"days": settings.PAYMENT_BACKDATE_DAYS})
    if kind == Payment.Kind.CASH and amount and cash_today(student, today) + amount >= settings.CASH_LIMIT_PER_DAY:
        errors.append(_("Cash of %(limit)s or more from one student in one day is not allowed by law. "
                        "Take the rest by cheque, DD or bank transfer.") % {"limit": inr(settings.CASH_LIMIT_PER_DAY)})
    if kind in (Payment.Kind.CHEQUE, Payment.Kind.DD):
        if not cheque_number.strip():
            errors.append(_("Write the cheque or DD number."))
        if not cheque_date:
            errors.append(_("Write the date on the cheque or DD."))
        if not bank_name.strip():
            errors.append(_("Write the bank of the cheque or DD."))
    if kind in BANK_KINDS:
        if account is None or account.kind != MoneyAccount.Kind.BANK:
            errors.append(_("Choose the bank account the money came into."))
        if not reference.strip():
            errors.append(_("Write the reference number (UTR) from the bank."))
        else:
            used = (Payment.objects.filter(reference__iexact=reference.strip()).exclude(status=Payment.Status.CANCELLED)
                    .select_related("receipt").first())
            if used:
                errors.append(_("This reference number is already on receipt %(receipt)s. Check the bank details.") % {
                    "receipt": used.receipt.display_number})
    if chosen is None:
        parts = oldest_first(lines, amount)
    else:
        parts = []
        for line in lines:
            part = chosen.get(line_key(line)) or ZERO
            if part < 0:
                errors.append(_("An amount cannot be less than 0."))
            elif part > line["owed"]:
                errors.append(_("%(line)s: %(part)s is more than what is owed on it (%(owed)s).") % {
                    "line": line["label"], "part": inr(part), "owed": inr(line["owed"])})
            elif part:
                parts.append((line, part))
        given = sum((p for _l, p in parts), ZERO)
        if given != amount and amount:
            errors.append(_("The amounts for the instalments add up to %(given)s, but %(amount)s was received. "
                            "They must be the same.") % {"given": inr(given), "amount": inr(amount)})
    return {"parts": parts, "lines": lines, "owed": owed, "after": owed - amount, "amount": amount}, errors


@transaction.atomic
def record_payment(*, request, student, amount, kind, received_on, chosen=None, cheque_number="", cheque_date=None,
                   bank_name="", paid_by="", account=None, reference=""):
    from apps.core.roles import Perm

    if kind in BANK_KINDS and not request.tenant.can(Perm.FEES_COLLECT_BANK):
        raise NotAllowed(_("Bank transfers and UPI are recorded by the accountant, head or chairman."))
    Student.objects.select_for_update().get(pk=student.pk)  # one payment for this student at a time
    plan, errors = check_payment(student=student, amount=amount, kind=kind, received_on=received_on, chosen=chosen,
                                 cheque_number=cheque_number, cheque_date=cheque_date, bank_name=bank_name,
                                 account=account, reference=reference)
    if errors:
        raise NotAllowed(errors[0])
    cheque = kind in (Payment.Kind.CHEQUE, Payment.Kind.DD)
    if kind not in BANK_KINDS:
        account = system_account(MoneyAccount.Kind.CHEQUES if cheque else MoneyAccount.Kind.CASH)
    payment = Payment.objects.create(
        student=student, kind=kind, amount=amount, received_on=received_on, account=account, reference=reference.strip(),
        cheque_number=cheque_number.strip(), cheque_date=cheque_date, bank_name=bank_name.strip(), paid_by=paid_by.strip(),
        status=Payment.Status.WAITING if cheque else Payment.Status.RECEIVED, collected_by=request.user)
    for line, part in plan["parts"]:
        Allocation.objects.create(payment=payment, charge_id=line["charge_id"], amount=part)
    LedgerEntry.objects.create(account=account, entry_date=received_on, amount=amount, kind=LedgerEntry.Kind.FEE_RECEIVED,
                               payment=payment, note=student.admission_number, created_by=request.user)
    year_label = financial_year(received_on)
    number, display = next_receipt_number(request.tenant.institute, year_label)
    receipt = Receipt.objects.create(payment=payment, financial_year=year_label, number=number, display_number=display,
                                     issued_by=request.user)
    audit.record("fee_payment_received", request=request, target=student, changes={
        "receipt": display, "amount": str(amount), "kind": kind,
        "lines": [[line["label"], str(part)] for line, part in plan["parts"]]})
    return receipt


def log_print(*, request, receipt):
    duplicate = receipt.prints.exists()
    ReceiptPrint.objects.create(receipt=receipt, printed_by=request.user, duplicate=duplicate)
    if duplicate:
        audit.record("receipt_reprinted", request=request, target=receipt.payment.student,
                     changes={"receipt": receipt.display_number})
    return duplicate


def receipt_lines(receipt):
    return list(receipt.payment.allocations.select_related("charge").order_by("charge__due_date", "pk"))


# --- Cheques and DDs: cleared or bounced -------------------------------------------------------------------------


def _check_settle_date(payment, day):
    if day is None:
        raise NotAllowed(_("Write the date."))
    if day > timezone.localdate():
        raise NotAllowed(_("The date cannot be in the future."))
    if day < payment.received_on:
        raise NotAllowed(_("The date cannot be before the day the cheque or DD was received (%(d)s).") % {
            "d": payment.received_on.strftime("%d-%m-%Y")})


def _net_by_charge(payment):
    return {r["charge_id"]: r["t"] for r in payment.allocations.values("charge_id").annotate(t=Sum("amount")).order_by()
            if r["t"]}


@transaction.atomic
def clear_cheque(*, request, payment, account, cleared_on):
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.WAITING:
        raise NotAllowed(_("This cheque or DD is not waiting to clear."))
    if account is None or account.kind != MoneyAccount.Kind.BANK:
        raise NotAllowed(_("Choose the bank account it was paid into."))
    _check_settle_date(payment, cleared_on)
    note = _("%(kind)s %(number)s, receipt %(receipt)s") % {"kind": payment.get_kind_display(), "number": payment.cheque_number,
                                                          "receipt": payment.receipt.display_number}
    LedgerEntry.objects.create(account=payment.account, entry_date=cleared_on, amount=-payment.amount,
                               kind=LedgerEntry.Kind.CHEQUE_CLEARED, payment=payment, note=note, created_by=request.user)
    LedgerEntry.objects.create(account=account, entry_date=cleared_on, amount=payment.amount,
                               kind=LedgerEntry.Kind.CHEQUE_CLEARED, payment=payment, note=note, created_by=request.user)
    payment.status, payment.settled_on = Payment.Status.CLEARED, cleared_on
    payment.save(update_fields=["status", "settled_on", "updated_at"])
    audit.record("cheque_cleared", request=request, target=payment.student,
                 changes={"receipt": payment.receipt.display_number, "account": str(account), "date": str(cleared_on)})


@transaction.atomic
def bounce_cheque(*, request, payment, bounced_on, reason):
    """The money goes out of "waiting to clear" and the student owes it again. The receipt stays, marked bounced."""
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.WAITING:
        raise NotAllowed(_("This cheque or DD is not waiting to clear."))
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    _check_settle_date(payment, bounced_on)
    for charge_id, net in _net_by_charge(payment).items():
        Allocation.objects.create(payment=payment, charge_id=charge_id, amount=-net)
    LedgerEntry.objects.create(account=payment.account, entry_date=bounced_on, amount=-payment.amount,
                               kind=LedgerEntry.Kind.CHEQUE_BOUNCED, payment=payment, note=reason[:300], created_by=request.user)
    payment.status, payment.settled_on, payment.bounce_reason = Payment.Status.BOUNCED, bounced_on, reason[:300]
    payment.save(update_fields=["status", "settled_on", "bounce_reason", "updated_at"])
    audit.record("cheque_bounced", request=request, target=payment.student,
                 changes={"receipt": payment.receipt.display_number, "amount": str(payment.amount), "reason": reason[:200]})


# --- Cancelling a receipt ------------------------------------------------------------------------------------------


def cancel_refusal(receipt):
    """Why this receipt cannot be cancelled now (None if it can)."""
    payment = receipt.payment
    if receipt.is_cancelled:
        return _("This receipt is already cancelled.")
    if payment.status == Payment.Status.BOUNCED:
        return _("The cheque or DD bounced, so the money is already taken back. The receipt cannot be cancelled.")
    if payment.status == Payment.Status.CLEARED:
        return _("The cheque or DD has cleared and the money is in the bank. Give it back with a refund instead.")
    if payment.allocations.filter(refund__isnull=False).exists():
        return _("Part of this payment was refunded. The receipt cannot be cancelled.")
    if handed_over(payment):
        close = payment.cash_close
        return _("This cash was handed over on %(d)s by %(who)s, so the receipt can no longer be cancelled. "
                 "To give the money back, use a refund on the student's Fees tab.") % {
            "d": timezone.localtime(close.submitted_at).strftime("%d-%m-%Y"), "who": close.handed_by.email}
    return None


def handed_over(payment):
    """A cash receipt already handed over in a cash close (step 8c)."""
    return payment.kind == Payment.Kind.CASH and payment.cash_close_id is not None


@transaction.atomic
def cancel_receipt(*, request, receipt, reason):
    receipt = Receipt.objects.select_for_update().select_related("payment").get(pk=receipt.pk)
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    refusal = cancel_refusal(receipt)
    if refusal:
        raise NotAllowed(refusal)
    payment = receipt.payment
    for charge_id, net in _net_by_charge(payment).items():
        Allocation.objects.create(payment=payment, charge_id=charge_id, amount=-net)
    LedgerEntry.objects.create(account=payment.account, entry_date=timezone.localdate(), amount=-payment.amount,
                               kind=LedgerEntry.Kind.RECEIPT_CANCELLED, payment=payment, note=reason[:300],
                               created_by=request.user)
    payment.status = Payment.Status.CANCELLED
    payment.save(update_fields=["status", "updated_at"])
    receipt.cancelled_at, receipt.cancelled_by, receipt.cancel_reason = timezone.now(), request.user, reason
    receipt.save(update_fields=["cancelled_at", "cancelled_by", "cancel_reason", "updated_at"])
    audit.record("receipt_cancelled", request=request, target=payment.student, changes={
        "receipt": receipt.display_number, "amount": str(payment.amount), "reason": reason[:200]})


# --- Money paid more than owed: use it for other instalments, or refund it -------------------------------------


def extra_lines(student):
    """Lines (all years) paid for more than they now cost, oldest first."""
    from apps.academics.models import AcademicYear
    from apps.fees.accounts import lines
    from apps.fees.models import Charge

    out = []
    for year in AcademicYear.objects.filter(pk__in=Charge.objects.filter(student=student).values("year")).order_by("name"):
        out += [line for line in lines(student, year) if line["owed"] < 0 and line["charge_id"]]
    return out


def extra_total(student):
    return sum((-line["owed"] for line in extra_lines(student)), ZERO)


def _take_from_extra(student, amount):
    """[(charge id, payment id, part)] taking `amount` from the overpaid lines: oldest line, newest payment first."""
    out, left = [], amount
    for line in extra_lines(student):
        excess = -line["owed"]
        per_payment = (Allocation.objects.filter(charge_id=line["charge_id"]).values("payment_id")
                       .annotate(t=Sum("amount")).filter(t__gt=0).order_by("-payment_id"))
        for row in per_payment:
            if left <= 0 or excess <= 0:
                break
            part = min(row["t"], excess, left)
            out.append((line["charge_id"], row["payment_id"], part))
            excess -= part
            left -= part
    return out


def plan_move(student):
    """What "use the extra amount for other instalments" would do. Saves nothing."""
    open_ = open_lines(student)
    amount = min(extra_total(student), sum((line["owed"] for line in open_), ZERO))
    return {"amount": amount, "from": extra_lines(student), "to": oldest_first(open_, amount)}


@transaction.atomic
def move_extra(*, request, student):
    Student.objects.select_for_update().get(pk=student.pk)
    plan = plan_move(student)
    if plan["amount"] <= 0:
        raise NotAllowed(_("There is no extra amount to use, or nothing left to pay."))
    sources = _take_from_extra(student, plan["amount"])
    targets = [[line["charge_id"], part] for line, part in plan["to"]]
    for charge_id, payment_id, part in sources:
        Allocation.objects.create(payment_id=payment_id, charge_id=charge_id, amount=-part, moved=True)
        while part > 0:
            target = targets[0]
            piece = min(part, target[1])
            Allocation.objects.create(payment_id=payment_id, charge_id=target[0], amount=piece, moved=True)
            part -= piece
            target[1] -= piece
            if target[1] == 0:
                targets.pop(0)
    audit.record("extra_payment_moved", request=request, target=student, changes={
        "amount": str(plan["amount"]), "to": [[line["label"], str(p)] for line, p in plan["to"]]})
    return plan


def refund_room(student):
    """What can still be asked for: the extra amount less refunds waiting or approved."""
    from .models import Refund

    pending = (Refund.objects.filter(student=student, status__in=[Refund.Status.ASKED, Refund.Status.APPROVED])
               .aggregate(t=Sum("amount"))["t"] or ZERO)
    return extra_total(student) - pending


@transaction.atomic
def ask_refund(*, request, student, amount, reason):
    from .models import Refund

    Student.objects.select_for_update().get(pk=student.pk)
    if not reason.strip():
        raise NotAllowed(_("Please write why."))
    room = refund_room(student)
    if amount is None or amount <= 0:
        raise NotAllowed(_("Write the amount to give back."))
    if amount > room:
        raise NotAllowed(_("A refund can only be up to what was paid more than owed (%(room)s).") % {"room": inr(room)})
    refund = Refund.objects.create(student=student, amount=amount, reason=reason, asked_by=request.user)
    audit.record("refund_asked", request=request, target=student, changes={"amount": str(amount), "reason": reason[:200]})
    return refund


@transaction.atomic
def decide_refund(*, request, refund, approve, note=""):
    from .models import Refund

    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.ASKED:
        raise NotAllowed(_("This refund has already been decided."))
    if not approve and not note.strip():
        raise NotAllowed(_("Please write why it is refused."))
    refund.status = Refund.Status.APPROVED if approve else Refund.Status.REFUSED
    refund.decided_by, refund.decided_at, refund.decision_note = request.user, timezone.now(), note
    refund.save()
    audit.record("refund_approved" if approve else "refund_refused", request=request, target=refund.student,
                 changes={"refund": refund.pk, "amount": str(refund.amount), "note": note[:200]})


@transaction.atomic
def pay_refund(*, request, refund, account, paid_on, reference=""):
    """Money goes out of an account; the extra amount on the student's lines goes down by the same amount."""
    from .models import Refund

    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    Student.objects.select_for_update().get(pk=refund.student_id)
    if refund.status != Refund.Status.APPROVED:
        raise NotAllowed(_("Only an approved refund can be paid out."))
    if account is None or account.kind not in (MoneyAccount.Kind.CASH, MoneyAccount.Kind.BANK):
        raise NotAllowed(_("Choose the cash or bank account the money is paid from."))
    if paid_on is None or paid_on > timezone.localdate():
        raise NotAllowed(_("Write the date paid (not in the future)."))
    if account.kind == MoneyAccount.Kind.BANK and not reference.strip():
        raise NotAllowed(_("Write the cheque or transfer reference."))
    if refund.amount > extra_total(refund.student):
        raise NotAllowed(_("The student no longer has this much paid more than owed (%(extra)s). Refuse this refund "
                           "and ask again.") % {"extra": inr(extra_total(refund.student))})
    for charge_id, payment_id, part in _take_from_extra(refund.student, refund.amount):
        Allocation.objects.create(payment_id=payment_id, charge_id=charge_id, amount=-part, refund=refund)
    year_label = "R/" + financial_year(paid_on)
    number, _display = next_receipt_number(request.tenant.institute, year_label)
    refund.number = f"{request.tenant.institute.code}/{year_label}/{number:05d}"
    refund.status, refund.account, refund.paid_on, refund.reference, refund.paid_by = (
        Refund.Status.PAID, account, paid_on, reference.strip(), request.user)
    refund.save()
    LedgerEntry.objects.create(account=account, entry_date=paid_on, amount=-refund.amount, kind=LedgerEntry.Kind.REFUND,
                               refund=refund, note=refund.number, created_by=request.user)
    audit.record("refund_paid", request=request, target=refund.student, changes={
        "refund": refund.number, "amount": str(refund.amount), "account": str(account)})
    return refund


# --- Amount in words (Indian system) ------------------------------------------------------------------------------

ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
        "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _below_thousand(n):
    words = []
    if n >= 100:
        words += [ONES[n // 100], "hundred"]
        n %= 100
    if n >= 20:
        words.append(TENS[n // 10] + (f"-{ONES[n % 10]}" if n % 10 else ""))
    elif n:
        words.append(ONES[n])
    return words


def in_words(amount):
    """12500.50 -> "Rupees twelve thousand five hundred and fifty paise only" (English; Hindi later)."""
    rupees = int(amount)
    paise = int((Decimal(amount) - rupees) * 100)
    words = []
    for size, name in ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand")):
        if rupees >= size:
            words += _below_thousand(rupees // size) if rupees // size < 1000 else in_words(rupees // size).split()[1:-1]
            words.append(name)
            rupees %= size
    words += _below_thousand(rupees)
    text = "Rupees " + (" ".join(words) or "zero")
    if paise:
        text += " and " + " ".join(_below_thousand(paise)) + " paise"
    return text + " only"
