from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField

from .models import MoneyAccount, Payment, ReceiptDetails

COUNTER_KINDS = [(Payment.Kind.CASH, _("Cash")), (Payment.Kind.CHEQUE, _("Cheque")), (Payment.Kind.DD, _("Demand draft (DD)"))]
BANK_KINDS = [(Payment.Kind.BANK_TRANSFER, _("Bank transfer")), (Payment.Kind.UPI, _("UPI to the bank account"))]


def bank_accounts():
    return MoneyAccount.objects.filter(kind=MoneyAccount.Kind.BANK, is_active=True)


class CollectForm(forms.Form):
    amount = forms.DecimalField(label=_("Amount received (₹)"), max_digits=12, decimal_places=2, min_value=Decimal("0.01"),
                                widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off",
                                                              "class": "big-input", "autofocus": True}))
    kind = forms.ChoiceField(label=_("How it was paid"), choices=COUNTER_KINDS, initial=Payment.Kind.CASH,
                             widget=forms.RadioSelect(attrs={"class": "kind-choice"}))
    received_on = DateDMYField(label=_("Date received"), required=False,
                               help_text=_("Only if the money came earlier than today. Cash is always today."))
    cheque_number = forms.CharField(label=_("Cheque or DD number"), max_length=30, required=False)
    cheque_date = DateDMYField(label=_("Date on the cheque or DD"), required=False)
    bank_name = forms.CharField(label=_("Bank of the cheque or DD"), max_length=100, required=False)
    account = forms.ModelChoiceField(label=_("Bank account the money came into"), queryset=MoneyAccount.unscoped.none(),
                                     required=False, empty_label=_("Choose…"))
    reference = forms.CharField(label=_("Reference number (UTR) from the bank"), max_length=50, required=False)
    paid_by = forms.CharField(label=_("Received from"), max_length=200, required=False,
                              help_text=_("The person who paid, as it should appear on the receipt."))

    CHEQUE_FIELDS = ("cheque_number", "cheque_date", "bank_name")
    BANK_FIELDS = ("account", "reference")

    def __init__(self, *args, allow_bank=False, **kwargs):
        super().__init__(*args, **kwargs)
        if allow_bank:
            self.fields["kind"].choices = COUNTER_KINDS + BANK_KINDS
            self.fields["account"].queryset = bank_accounts()
        else:
            del self.fields["account"], self.fields["reference"]
        self.allow_bank = allow_bank


class ReceiptDetailsForm(forms.ModelForm):
    class Meta:
        model = ReceiptDetails
        fields = ["legal_name", "address", "phone", "registration_number"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def validate_unique(self):
        pass  # one row per institute, found by the view


class BankAccountForm(forms.ModelForm):
    class Meta:
        model = MoneyAccount
        fields = ["name", "bank_name", "last_digits", "is_active"]

    def clean_last_digits(self):
        digits = self.cleaned_data["last_digits"].strip()
        if digits and not (len(digits) == 4 and digits.isdigit()):
            raise forms.ValidationError(_("Write only the last 4 digits, for example 1234."))
        return digits


class ReasonForm(forms.Form):
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)


class ClearForm(forms.Form):
    account = forms.ModelChoiceField(label=_("Paid into the bank account"), queryset=MoneyAccount.unscoped.none(),
                                     empty_label=_("Choose…"))
    day = DateDMYField(label=_("Date it cleared"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = bank_accounts()


class BounceForm(forms.Form):
    day = DateDMYField(label=_("Date it bounced"))
    reason = forms.CharField(label=_("Why it bounced"), max_length=300,
                             help_text=_("As the bank wrote it, for example: Funds insufficient."))


class RefundAskForm(forms.Form):
    amount = forms.DecimalField(label=_("Amount to give back (₹)"), max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)


class RefundPayForm(forms.Form):
    account = forms.ModelChoiceField(label=_("Paid from"), queryset=MoneyAccount.unscoped.none(), empty_label=_("Choose…"))
    day = DateDMYField(label=_("Date paid"))
    reference = forms.CharField(label=_("Cheque or transfer reference"), max_length=50, required=False,
                                help_text=_("Needed when paid from a bank account."))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = MoneyAccount.objects.filter(
            kind__in=[MoneyAccount.Kind.CASH, MoneyAccount.Kind.BANK], is_active=True)


class NoteForm(forms.Form):
    note = forms.CharField(label=_("Note"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000, required=False)


class HandOverForm(forms.Form):
    handed_over = forms.DecimalField(label=_("Cash you are handing over (₹)"), max_digits=12, decimal_places=2,
                                     min_value=Decimal("0"),
                                     widget=forms.TextInput(attrs={"inputmode": "decimal", "class": "big-input",
                                                                   "autocomplete": "off", "autofocus": True}),
                                     help_text=_("Count the cash in your hand and write the total."))
    note = forms.CharField(label=_("Note"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000, required=False,
                           help_text=_("Needed if the cash is different from what is expected."))


class CountForm(forms.Form):
    counted = forms.DecimalField(label=_("Cash you counted (₹)"), max_digits=12, decimal_places=2, min_value=Decimal("0"),
                                 widget=forms.TextInput(attrs={"inputmode": "decimal", "class": "big-input",
                                                               "autocomplete": "off", "autofocus": True}))
    note = forms.CharField(label=_("Note"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000, required=False,
                           help_text=_("Needed if the counted cash is different from what is expected."))


class DepositForm(forms.Form):
    account = forms.ModelChoiceField(label=_("Bank account"), queryset=MoneyAccount.unscoped.none(), empty_label=_("Choose…"))
    day = DateDMYField(label=_("Date paid into the bank"))
    slip_number = forms.CharField(label=_("Deposit slip number"), max_length=50)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = bank_accounts()
