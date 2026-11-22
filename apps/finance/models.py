"""
Finance: where money is (money accounts), the append-only ledger, fee payments, which
instalments each payment pays (allocations), and receipts.

- LedgerEntry, Allocation and ReceiptPrint rows are never changed or deleted.
- A Payment's amount and details never change; only its status moves forward (services.py).
- A Receipt is never deleted; a cancellation fills in its cancellation fields, once.
Money is DecimalField (never float).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel

MONEY = {"max_digits": 12, "decimal_places": 2}


class AppendOnly(TenantModel):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(f"{type(self).__name__} rows are never changed; add a new entry instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(f"{type(self).__name__} rows are never deleted; add a new entry instead.")


class ReceiptDetails(TenantModel):
    """What the institute prints at the top of every receipt."""

    legal_name = models.CharField(_("legal name of the institute"), max_length=200,
                                  help_text=_("As on the registration certificate."))
    address = models.TextField(_("address"))
    phone = models.CharField(_("phone number"), max_length=50)
    registration_number = models.CharField(_("registration number"), max_length=100, blank=True,
                                           help_text=_("Optional. For example the trust or society registration number."))

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institute"], name="finance_receipt_details_one")]


class MoneyAccount(TenantModel):
    class Kind(models.TextChoices):
        CASH = "cash", _("Cash in hand")
        CHEQUES = "cheques", _("Cheques and DDs waiting to clear")
        BANK = "bank", _("Bank account")

    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(_("name"), max_length=100, help_text=_("For example: SBI current account"))
    bank_name = models.CharField(_("bank and branch"), max_length=200, blank=True)
    last_digits = models.CharField(_("last 4 digits of the account number"), max_length=4, blank=True)
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [
            # One "Cash in hand" and one "Cheques waiting to clear" per institute.
            models.UniqueConstraint(fields=["institute", "kind"], condition=~Q(kind="bank"), name="finance_one_cash_account"),
        ]

    def __str__(self):
        if self.kind == self.Kind.BANK and self.last_digits:
            return f"{self.name} (…{self.last_digits})"
        return self.name


class Payment(TenantModel):
    class Kind(models.TextChoices):
        CASH = "cash", _("Cash")
        CHEQUE = "cheque", _("Cheque")
        DD = "dd", _("Demand draft (DD)")
        BANK_TRANSFER = "bank_transfer", _("Bank transfer")
        UPI = "upi", _("UPI to the bank account")

    class Status(models.TextChoices):
        RECEIVED = "received", _("Received")
        WAITING = "waiting", _("Waiting to clear")
        CLEARED = "cleared", _("Cleared")
        BOUNCED = "bounced", _("Bounced")
        CANCELLED = "cancelled", _("Cancelled")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="payments")
    kind = models.CharField(_("how it was paid"), max_length=15, choices=Kind.choices, default=Kind.CASH)
    amount = models.DecimalField(_("amount received"), **MONEY)
    received_on = models.DateField(_("date received"))
    account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name="payments")
    cheque_number = models.CharField(_("cheque or DD number"), max_length=30, blank=True)
    cheque_date = models.DateField(_("date on the cheque or DD"), null=True, blank=True)
    bank_name = models.CharField(_("bank of the cheque or DD"), max_length=100, blank=True)
    reference = models.CharField(_("reference number (UTR)"), max_length=50, blank=True)
    paid_by = models.CharField(_("received from"), max_length=200, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)
    settled_on = models.DateField(_("date cleared or bounced"), null=True, blank=True)
    bounce_reason = models.CharField(_("why it bounced"), max_length=300, blank=True)
    cash_close = models.ForeignKey("CashClose", on_delete=models.PROTECT, null=True, blank=True, related_name="payments")

    class Meta:
        ordering = ["-recorded_at"]
        indexes = [models.Index(fields=["institute", "received_on"], name="finance_payment_day"),
                   models.Index(fields=["institute", "collected_by", "received_on"], name="finance_payment_person_day")]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="finance_payment_amount_positive")]

    # Only these may change after saving (through services.py, forward only).
    CHANGEABLE = {"status", "settled_on", "bounce_reason", "cash_close", "updated_at"}

    def save(self, *args, **kwargs):
        if not self._state.adding and set(kwargs.get("update_fields") or ["*"]) - self.CHANGEABLE != set():
            raise PermissionError("A payment's amount and details are never changed; cancel the receipt instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Payments are never deleted; cancel the receipt instead.")

    @property
    def is_cheque(self):
        return self.kind in (self.Kind.CHEQUE, self.Kind.DD)


class Allocation(AppendOnly):
    """
    Which fee line a payment pays. `charge` is the line's fee entry (or late fine entry).
    The allocations of a payment add up to its amount, less what was refunded from it
    (a refund adds negative allocations that point at the refund).
    """

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    charge = models.ForeignKey("fees.Charge", on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(**MONEY)
    refund = models.ForeignKey("Refund", on_delete=models.PROTECT, null=True, blank=True, related_name="allocations")
    moved = models.BooleanField(default=False)  # part of "use the extra amount for other instalments"
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="finance_allocation_not_zero")]


class LedgerEntry(AppendOnly):
    """Money in (+) or out (−) of one money account. The balance of an account is the sum of its entries."""

    class Kind(models.TextChoices):
        FEE_RECEIVED = "fee_received", _("Fee received")
        RECEIPT_CANCELLED = "receipt_cancelled", _("Receipt cancelled")
        CHEQUE_CLEARED = "cheque_cleared", _("Cheque or DD cleared")
        CHEQUE_BOUNCED = "cheque_bounced", _("Cheque or DD bounced")
        DEPOSIT = "deposit", _("Cash deposited in the bank")
        CASH_DIFFERENCE = "cash_difference", _("Cash short or over")
        REFUND = "refund", _("Refund paid")

    account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name="entries")
    entry_date = models.DateField()
    amount = models.DecimalField(**MONEY)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    refund = models.ForeignKey("Refund", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["entry_date", "recorded_at", "pk"]
        indexes = [models.Index(fields=["institute", "account", "entry_date"], name="finance_ledger_account_day")]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="finance_ledger_not_zero")]


class ReceiptCounter(TenantModel):
    """
    The last number used, per institute and financial year ("2026-27"), locked while a number is taken.
    Refund notes have their own sequence ("R/2026-27").
    """

    financial_year = models.CharField(max_length=12)
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institute", "financial_year"], name="finance_counter_one")]


class Receipt(TenantModel):
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="receipt")
    financial_year = models.CharField(max_length=7)
    number = models.PositiveIntegerField()
    display_number = models.CharField(_("receipt number"), max_length=40)
    issued_at = models.DateTimeField(default=timezone.now)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    cancel_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(fields=["institute", "financial_year", "number"], name="finance_receipt_number_unique"),
            models.CheckConstraint(condition=Q(cancelled_at__isnull=True) | ~Q(cancel_reason=""),
                                   name="finance_receipt_cancel_reason"),
        ]

    def __str__(self):
        return self.display_number

    CHANGEABLE = {"cancelled_at", "cancelled_by", "cancel_reason", "updated_at"}

    def save(self, *args, **kwargs):
        if not self._state.adding:
            if set(kwargs.get("update_fields") or []) - self.CHANGEABLE:
                raise PermissionError("A receipt is never changed; it can only be cancelled.")
            if type(self).objects.filter(pk=self.pk, cancelled_at__isnull=False).exists():
                raise PermissionError("This receipt is already cancelled.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Receipts are never deleted; cancel it with a reason instead.")

    @property
    def is_cancelled(self):
        return self.cancelled_at is not None


class ReceiptPrint(AppendOnly):
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="prints")
    printed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    printed_at = models.DateTimeField(default=timezone.now)
    duplicate = models.BooleanField(default=False)


class Refund(TenantModel):
    """
    Money given back to a student, only from what they paid more than owed. The accountant asks,
    the chairman or head approves, then the accountant records it as paid out (a numbered refund note).
    """

    class Status(models.TextChoices):
        ASKED = "asked", _("Waiting for approval")
        APPROVED = "approved", _("Approved, not paid yet")
        REFUSED = "refused", _("Refused")
        PAID = "paid", _("Paid out")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(_("amount to give back"), **MONEY)
    reason = models.TextField(_("why"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ASKED)
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    asked_at = models.DateTimeField(default=timezone.now)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(_("note"), blank=True)
    account = models.ForeignKey(MoneyAccount, verbose_name=_("paid from"), on_delete=models.PROTECT, null=True,
                                blank=True, related_name="refunds")
    paid_on = models.DateField(_("date paid"), null=True, blank=True)
    reference = models.CharField(_("cheque or transfer reference"), max_length=50, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    number = models.CharField(_("refund note number"), max_length=40, blank=True)
    cash_close = models.ForeignKey("CashClose", on_delete=models.PROTECT, null=True, blank=True, related_name="refunds")

    class Meta:
        ordering = ["-asked_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="finance_refund_amount_positive")]

    def __str__(self):
        return self.number or f"{self.student} {self.amount}"

    def delete(self, *args, **kwargs):
        raise PermissionError("Refunds are never deleted.")


class Deposit(TenantModel):
    """Counted cash paid into a bank account. Never changed or deleted."""

    account = models.ForeignKey(MoneyAccount, verbose_name=_("bank account"), on_delete=models.PROTECT, related_name="deposits")
    deposited_on = models.DateField(_("date paid into the bank"))
    slip_number = models.CharField(_("deposit slip number"), max_length=50)
    total = models.DecimalField(**MONEY)
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-deposited_on", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(total__gt=0), name="finance_deposit_total_positive")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Deposits are never changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Deposits are never deleted.")


class CashClose(TenantModel):
    """
    One handover of cash by one person: all their cash not yet handed over (cash receipts, less cash
    refunds they paid out), plus the cheques and DDs they collected. Then a different person counts it
    (any difference is recorded with a note), and the counted cash is paid into the bank (Deposit).
    """

    class Status(models.TextChoices):
        SUBMITTED = "submitted", _("Handed over, waiting to be counted")
        COUNTED = "counted", _("Counted, not yet in the bank")
        DEPOSITED = "deposited", _("Paid into the bank")

    handed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(default=timezone.now)
    expected = models.DecimalField(_("cash expected"), **MONEY)
    handed_over = models.DecimalField(_("cash handed over"), **MONEY)
    note = models.TextField(_("note"), blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SUBMITTED)
    counted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    counted_at = models.DateTimeField(null=True, blank=True)
    counted = models.DecimalField(_("cash counted"), null=True, blank=True, **MONEY)
    difference = models.DecimalField(_("difference"), null=True, blank=True, **MONEY,
                                     help_text=_("Counted less expected: below 0 means cash is short."))
    count_note = models.TextField(_("note about the count"), blank=True)
    deposit = models.ForeignKey(Deposit, on_delete=models.PROTECT, null=True, blank=True, related_name="closes")

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.CheckConstraint(condition=Q(expected__gte=0) & Q(handed_over__gte=0), name="finance_close_not_negative"),
            # A difference is never recorded without a note.
            models.CheckConstraint(condition=Q(difference__isnull=True) | Q(difference=0) | ~Q(count_note=""),
                                   name="finance_close_difference_note"),
        ]

    def delete(self, *args, **kwargs):
        raise PermissionError("Cash closes are never deleted.")
