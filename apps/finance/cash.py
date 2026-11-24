"""
The daily cash close and bank deposits. Every write goes through here (with the activity log).

1. Hand over: a person hands over all their cash not yet handed over (cash receipts, less cash
   refunds they paid out) and the cheques/DDs they collected. They write how much cash they hand over.
2. Count: a different person (head, chairman or another accountant) counts it. Any difference from
   the expected amount needs a note and is recorded in the money book as "Cash short or over".
3. Deposit: counted cash is paid into a bank account: out of "Cash in hand", into the bank.
A cash receipt in a handed-over close can no longer be cancelled (services.cancel_refusal).
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import audit, same_person
from apps.core.templatetags.display import inr

from .models import CashClose, Deposit, LedgerEntry, MoneyAccount, Payment, Refund
from .services import NotAllowed, system_account

ZERO = Decimal(0)


def not_handed_over(user):
    """What `user` holds and has not handed over yet."""
    cash = (Payment.objects.filter(collected_by=user, kind=Payment.Kind.CASH, cash_close__isnull=True)
            .exclude(status=Payment.Status.CANCELLED).select_related("student", "receipt").order_by("recorded_at"))
    cheques = (Payment.objects.filter(collected_by=user, kind__in=[Payment.Kind.CHEQUE, Payment.Kind.DD],
                                      cash_close__isnull=True).exclude(status=Payment.Status.CANCELLED)
               .select_related("student", "receipt").order_by("recorded_at"))
    refunds = (Refund.objects.filter(paid_by=user, status=Refund.Status.PAID, account__kind=MoneyAccount.Kind.CASH,
                                     cash_close__isnull=True).select_related("student"))
    cash_in = sum((p.amount for p in cash), ZERO)
    cash_out = sum((r.amount for r in refunds), ZERO)
    return {"cash": list(cash), "cheques": list(cheques), "refunds": list(refunds), "cash_in": cash_in,
            "cash_out": cash_out, "expected": cash_in - cash_out,
            "cheque_total": sum((p.amount for p in cheques), ZERO)}


def check_handover(user, handed_over, note):
    held = not_handed_over(user)
    errors = []
    if not (held["cash"] or held["cheques"] or held["refunds"]):
        errors.append(_("You have nothing to hand over: all your collections are already handed over."))
    if held["expected"] < 0:
        errors.append(_("You paid out more cash in refunds than you collected. Ask the accountant to count this with you."))
    if handed_over is None or handed_over < 0:
        errors.append(_("Write how much cash you are handing over (0 if none)."))
    elif handed_over != held["expected"] and not note.strip():
        errors.append(_("You are handing over %(given)s but %(expected)s is expected. Write a note to say why.") % {
            "given": inr(handed_over), "expected": inr(held["expected"])})
    return held, errors


@transaction.atomic
def hand_over(*, request, handed_over, note=""):
    user = request.user
    # Lock this person's open collections so nothing is handed over twice.
    list(Payment.objects.select_for_update().filter(collected_by=user, cash_close__isnull=True))
    held, errors = check_handover(user, handed_over, note)
    if errors:
        raise NotAllowed(errors[0])
    close = CashClose.objects.create(handed_by=user, expected=held["expected"], handed_over=handed_over, note=note)
    for p in held["cash"] + held["cheques"]:
        p.cash_close = close
        p.save(update_fields=["cash_close", "updated_at"])
    for r in held["refunds"]:
        r.cash_close = close
        r.save(update_fields=["cash_close", "updated_at"])
    audit.record("cash_handed_over", request=request, changes={
        "close": close.pk, "expected": str(held["expected"]), "handed_over": str(handed_over),
        "receipts": len(held["cash"]), "cheques": len(held["cheques"]), "note": note[:200]})
    return close


def own_close(close, user):
    """Different-person rule (apps/core/same_person.py CASH_COUNT): this person handed the cash over."""
    return close.handed_by_id == user.pk


def count_refusal(close, user, on_purpose=False):
    """Why this person cannot count this cash, or None. `on_purpose`: see apps/core/same_person.py."""
    if close.status != CashClose.Status.SUBMITTED:
        return _("This cash has already been counted.")
    if own_close(close, user):
        return same_person.refusal(user, _(
            "You handed over this cash, so someone else must count it: the head, the chairman or another accountant."),
            on_purpose=on_purpose)
    return None


@transaction.atomic
def count(*, request, close, counted, note="", on_purpose=False):
    close = CashClose.objects.select_for_update().get(pk=close.pk)
    refusal = count_refusal(close, request.user, on_purpose)
    if refusal:
        raise NotAllowed(refusal)
    if counted is None or counted < 0:
        raise NotAllowed(_("Write the cash you counted."))
    difference = counted - close.expected
    if difference and not note.strip():
        raise NotAllowed(_("The counted cash is different from what was expected. Write a note to say why."))
    if difference:
        LedgerEntry.objects.create(account=system_account(MoneyAccount.Kind.CASH), entry_date=timezone.localdate(),
                                   amount=difference, kind=LedgerEntry.Kind.CASH_DIFFERENCE, note=note[:300],
                                   created_by=request.user)
    close.status, close.counted, close.difference, close.count_note = CashClose.Status.COUNTED, counted, difference, note
    close.counted_by, close.counted_at = request.user, timezone.now()
    close.save()
    audit.record("cash_counted", request=request, changes={
        "close": close.pk, "expected": str(close.expected), "counted": str(counted), "difference": str(difference),
        "note": note[:200]})
    if own_close(close, request.user):
        same_person.record(request, same_person.CASH_COUNT, close, close=close.pk)
    return close


def difference_words(difference):
    if not difference:
        return _("No difference.")
    if difference < 0:
        return _("%(amount)s less than expected (cash short).") % {"amount": inr(-difference)}
    return _("%(amount)s more than expected (cash over).") % {"amount": inr(difference)}


def waiting_to_deposit():
    return CashClose.objects.filter(status=CashClose.Status.COUNTED).select_related("handed_by", "counted_by").order_by("counted_at")


@transaction.atomic
def deposit(*, request, closes, account, deposited_on, slip_number):
    closes = list(CashClose.objects.select_for_update().filter(pk__in=[c.pk for c in closes]))
    if not closes:
        raise NotAllowed(_("Tick at least one counted handover."))
    if any(c.status != CashClose.Status.COUNTED for c in closes):
        raise NotAllowed(_("Only counted cash can be paid into the bank."))
    if account is None or account.kind != MoneyAccount.Kind.BANK:
        raise NotAllowed(_("Choose the bank account."))
    if deposited_on is None or deposited_on > timezone.localdate():
        raise NotAllowed(_("Write the date paid into the bank (not in the future)."))
    if not slip_number.strip():
        raise NotAllowed(_("Write the deposit slip number."))
    total = sum((c.counted for c in closes), ZERO)
    if total <= 0:
        raise NotAllowed(_("There is no cash to pay into the bank in these handovers."))
    dep = Deposit.objects.create(account=account, deposited_on=deposited_on, slip_number=slip_number.strip(), total=total,
                                 made_by=request.user)
    note = _("Deposit slip %(slip)s") % {"slip": dep.slip_number}
    LedgerEntry.objects.create(account=system_account(MoneyAccount.Kind.CASH), entry_date=deposited_on, amount=-total,
                               kind=LedgerEntry.Kind.DEPOSIT, note=note, created_by=request.user)
    LedgerEntry.objects.create(account=account, entry_date=deposited_on, amount=total, kind=LedgerEntry.Kind.DEPOSIT,
                               note=note, created_by=request.user)
    for c in closes:
        c.status, c.deposit = CashClose.Status.DEPOSITED, dep
        c.save(update_fields=["status", "deposit", "updated_at"])
    audit.record("cash_deposited", request=request, target=dep, changes={
        "total": str(total), "account": str(account), "slip": dep.slip_number, "closes": [c.pk for c in closes]})
    return dep


# --- Today's money -----------------------------------------------------------------------------------------------


def today_summary(day):
    from .services import balance

    payments = Payment.objects.filter(received_on=day).exclude(status=Payment.Status.CANCELLED)
    kinds = dict(Payment.Kind.choices)
    by_kind = [(kinds[r["kind"]], r["n"], r["t"]) for r in
               payments.values("kind").annotate(t=Sum("amount"), n=Count("id")).order_by("kind")]
    by_person = list(payments.values("collected_by__email").annotate(t=Sum("amount")).order_by("collected_by__email"))
    holding = []
    from django.contrib.auth import get_user_model

    people = set(Payment.objects.filter(kind=Payment.Kind.CASH, cash_close__isnull=True)
                 .exclude(status=Payment.Status.CANCELLED).values_list("collected_by", flat=True))
    people |= set(Refund.objects.filter(status=Refund.Status.PAID, account__kind=MoneyAccount.Kind.CASH,
                                        cash_close__isnull=True).values_list("paid_by", flat=True))
    for user in get_user_model().objects.filter(pk__in=people).order_by("email"):
        held = not_handed_over(user)
        if held["expected"]:
            holding.append((user.email, held["expected"]))
    submitted = CashClose.objects.filter(status=CashClose.Status.SUBMITTED)
    counted = CashClose.objects.filter(status=CashClose.Status.COUNTED)
    waiting_cheques = Payment.objects.filter(status=Payment.Status.WAITING)
    accounts = list(MoneyAccount.objects.filter(is_active=True))
    for a in accounts:
        a.balance = balance(a)
    return {
        "by_kind": by_kind, "by_person": by_person, "total": payments.aggregate(t=Sum("amount"))["t"] or ZERO,
        "holding": holding, "holding_total": sum((t for _e, t in holding), ZERO),
        "submitted_n": submitted.count(), "submitted_total": submitted.aggregate(t=Sum("handed_over"))["t"] or ZERO,
        "counted_n": counted.count(), "counted_total": counted.aggregate(t=Sum("counted"))["t"] or ZERO,
        "cheques_n": waiting_cheques.count(), "cheques_total": waiting_cheques.aggregate(t=Sum("amount"))["t"] or ZERO,
        "refunds_total": Refund.objects.filter(status=Refund.Status.PAID, paid_on=day).aggregate(t=Sum("amount"))["t"] or ZERO,
        "differences": CashClose.objects.filter(counted_at__date=day).exclude(difference=0).exclude(difference__isnull=True),
        "accounts": accounts,
    }
