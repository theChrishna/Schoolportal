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


def check_payment(*, student, amount, kind, received_on, chosen=None, cheque_number="", cheque_date=None,
                  bank_name="", today=None):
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
                   bank_name="", paid_by=""):
    if kind not in (Payment.Kind.CASH, Payment.Kind.CHEQUE, Payment.Kind.DD):
        raise NotAllowed(_("Bank transfers and UPI are recorded on their own page."))
    Student.objects.select_for_update().get(pk=student.pk)  # one payment for this student at a time
    plan, errors = check_payment(student=student, amount=amount, kind=kind, received_on=received_on, chosen=chosen,
                                 cheque_number=cheque_number, cheque_date=cheque_date, bank_name=bank_name)
    if errors:
        raise NotAllowed(errors[0])
    cheque = kind != Payment.Kind.CASH
    account = system_account(MoneyAccount.Kind.CHEQUES if cheque else MoneyAccount.Kind.CASH)
    payment = Payment.objects.create(
        student=student, kind=kind, amount=amount, received_on=received_on, account=account,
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
