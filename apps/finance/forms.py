from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.fields import DateDMYField

from .models import MoneyAccount, Payment, ReceiptDetails

COUNTER_KINDS = [(Payment.Kind.CASH, _("Cash")), (Payment.Kind.CHEQUE, _("Cheque")), (Payment.Kind.DD, _("Demand draft (DD)"))]


class CollectForm(forms.Form):
    amount = forms.DecimalField(label=_("Amount received (₹)"), max_digits=12, decimal_places=2, min_value=Decimal("0.01"),
                                widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off",
                                                              "class": "big-input", "autofocus": True}))
    kind = forms.ChoiceField(label=_("How it was paid"), choices=COUNTER_KINDS, initial=Payment.Kind.CASH,
                             widget=forms.RadioSelect(attrs={"class": "kind-choice"}))
    received_on = DateDMYField(label=_("Date received"), required=False,
                               help_text=_("Only for a cheque or DD received earlier. Cash is always today."))
    cheque_number = forms.CharField(label=_("Cheque or DD number"), max_length=30, required=False)
    cheque_date = DateDMYField(label=_("Date on the cheque or DD"), required=False)
    bank_name = forms.CharField(label=_("Bank of the cheque or DD"), max_length=100, required=False)
    paid_by = forms.CharField(label=_("Received from"), max_length=200, required=False,
                              help_text=_("The person who paid, as it should appear on the receipt."))

    CHEQUE_FIELDS = ("received_on", "cheque_number", "cheque_date", "bank_name")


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
