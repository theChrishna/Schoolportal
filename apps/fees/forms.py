from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.academics.models import AcademicYear
from apps.core.fields import DateDMYField

from .models import Concession, FeeHead, Instalment, InstalmentPlan, LateFineRule
from .services import PATTERNS

MONEY_FIELD = {"max_digits": 12, "decimal_places": 2, "min_value": Decimal("0.01")}


class FeeHeadForm(forms.ModelForm):
    class Meta:
        model = FeeHead
        fields = ["name", "who_pays", "position", "is_active"]
        widgets = {"who_pays": forms.RadioSelect}

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if FeeHead.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(_("Another fee already has this name."))
        return name

    def validate_unique(self):
        pass  # checked above, within the current institute


class PlanForm(forms.Form):
    year = forms.ModelChoiceField(label=_("Academic year"), queryset=AcademicYear.unscoped.none(), empty_label=None)
    name = forms.CharField(label=_("Name of the plan"), max_length=100, help_text=_("For example: Two instalments"))
    pattern = forms.ChoiceField(label=_("How often"), choices=[(k, v[1]) for k, v in PATTERNS.items()],
                                widget=forms.RadioSelect, initial="two")
    first_due = DateDMYField(label=_("Last day to pay the first instalment"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["year"].queryset = AcademicYear.objects.filter(is_closed=False)

    def clean(self):
        cleaned = super().clean()
        year, name = cleaned.get("year"), cleaned.get("name")
        if year and name and InstalmentPlan.objects.filter(year=year, name__iexact=name.strip()).exists():
            self.add_error("name", _("This year already has a plan with this name."))
        return cleaned


class InstalmentForm(forms.ModelForm):
    due_date = DateDMYField(label=_("Last day to pay"))

    class Meta:
        model = Instalment
        fields = ["label", "due_date", "share"]


class BaseInstalmentFormSet(forms.BaseModelFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]
        if not kept:
            raise forms.ValidationError(_("A plan needs at least one instalment."))
        total = sum(f.cleaned_data["share"] for f in kept)
        if total != 100:
            raise forms.ValidationError(_("The shares add up to %(total)s %%. They must add up to 100 %%.") % {"total": total})


InstalmentFormSet = forms.modelformset_factory(Instalment, form=InstalmentForm, formset=BaseInstalmentFormSet,
                                               extra=1, can_delete=True)


class RatesForm(forms.Form):
    """The fees of one class for one year: an amount and a plan for each fee head."""

    def __init__(self, *args, heads, plans, rates, **kwargs):
        super().__init__(*args, **kwargs)
        self.heads, self.rates = heads, rates
        self.rows = []
        for head in heads:
            rate = rates.get(head.pk)
            locked = bool(rate and rate.is_charged)
            amount = forms.DecimalField(label=head.name, required=False, disabled=locked, **MONEY_FIELD,
                                        initial=rate.amount if rate else None)
            plan = forms.ModelChoiceField(label=_("Instalment plan for %(fee)s") % {"fee": head.name}, queryset=plans,
                                          required=False, disabled=locked, initial=rate.plan_id if rate else None,
                                          empty_label=_("Choose…"))
            amount.widget.attrs["aria-label"] = _("%(fee)s: fee for the whole year") % {"fee": head.name}
            plan.widget.attrs["aria-label"] = plan.label
            self.fields[f"amount_{head.pk}"] = amount
            self.fields[f"plan_{head.pk}"] = plan
        for head in heads:
            self.rows.append((head, self[f"amount_{head.pk}"], self[f"plan_{head.pk}"], rates.get(head.pk)))

    def clean(self):
        cleaned = super().clean()
        for head in self.heads:
            amount, plan = cleaned.get(f"amount_{head.pk}"), cleaned.get(f"plan_{head.pk}")
            if amount and not plan:
                self.add_error(f"plan_{head.pk}", _("Choose when this fee is paid."))
            if plan and not amount:
                self.add_error(f"amount_{head.pk}", _("Write the fee for the whole year, or leave the plan empty."))
        return cleaned


class CorrectRateForm(forms.Form):
    amount = forms.DecimalField(label=_("Correct fee for the whole year"), **MONEY_FIELD)
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000,
                             help_text=_("For example: the fee was typed wrongly, or the management changed it."))


class CopyForm(forms.Form):
    from_year = forms.ModelChoiceField(label=_("Copy from"), queryset=AcademicYear.unscoped.none(), empty_label=None)
    to_year = forms.ModelChoiceField(label=_("Copy to"), queryset=AcademicYear.unscoped.none(), empty_label=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["from_year"].queryset = AcademicYear.objects.all()
        self.fields["to_year"].queryset = AcademicYear.objects.filter(is_closed=False)


# --- Step 7c: concessions, late fines, lists ----------------------------------------------------------------------


class ConcessionForm(forms.Form):
    kind = forms.ChoiceField(label=_("Kind of concession"), choices=Concession.Kind.choices, widget=forms.RadioSelect)
    head = forms.ModelChoiceField(label=_("For which fee"), queryset=FeeHead.unscoped.none(), required=False,
                                  empty_label=_("All fees"))
    percent = forms.DecimalField(label=_("Share of the fee taken off (%)"), required=False, max_digits=5,
                                 decimal_places=2, min_value=Decimal("0.01"), max_value=Decimal("100"),
                                 help_text=_("For example 50 for half the fee. Or leave empty and write an amount below."))
    amount = forms.DecimalField(label=_("Or: amount taken off for the whole year (₹)"), required=False, **MONEY_FIELD)
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 3}), max_length=2000,
                             help_text=_("For example the name and class of the brother or sister, or the RTE admission order number."))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["head"].queryset = FeeHead.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == Concession.Kind.RTE:
            cleaned["head"], cleaned["percent"], cleaned["amount"] = None, Decimal(100), None
            return cleaned
        percent, amount = cleaned.get("percent"), cleaned.get("amount")
        if percent is None and amount is None and "percent" not in self.errors and "amount" not in self.errors:
            self.add_error("percent", _("Write a share (%) or an amount."))
        if percent is not None and amount is not None:
            self.add_error("amount", _("Write either a share (%) or an amount, not both."))
        return cleaned


class NoteForm(forms.Form):
    note = forms.CharField(label=_("Note"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000, required=False)


class ReasonForm(forms.Form):
    reason = forms.CharField(label=_("Why"), widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)


class LateFineRuleForm(forms.ModelForm):
    class Meta:
        model = LateFineRule
        fields = ["grace_days", "amount", "cap"]

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("amount") and cleaned.get("cap") and cleaned["cap"] < cleaned["amount"]:
            self.add_error("cap", _("The most fine for a student cannot be less than one fine."))
        return cleaned


# --- Fee agreed at admission (apps/fees/agreements.py) ------------------------------------------------------------------


class AgreedFeeForm(forms.Form):
    """
    The fee part of a new admission (and of "Change the agreed fee" on the Fees tab).
    takes_<head id>: optional fees the student takes (admission only). agreed_<head id>: the agreed amount for the year,
    only for people with fees.agree. A reason is needed as soon as any agreed amount differs from the standard.
    """

    reason_kind = forms.ChoiceField(label=_("Why is the fee different?"), required=False)
    reason = forms.CharField(label=_("A few words about it"), max_length=500, required=False,
                             help_text=_("For example: father works in the library; elder sister in BA Year 2."))

    def __init__(self, *args, year=None, school_class=None, can_agree=False, ask_takes=True, takes=None, start=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .agreements import optional_heads, standard_lines
        from .models import FeeAgreement

        self.year, self.school_class, self.can_agree = year, school_class, can_agree
        self.fields["reason_kind"].choices = [("", _("Choose…"))] + list(FeeAgreement.Reason.choices)
        self.optional = optional_heads(year, school_class) if ask_takes else []
        for head in self.optional:
            self.fields[f"takes_{head.pk}"] = forms.BooleanField(
                label=_("Takes %(fee)s") % {"fee": head.name}, required=False)
        if takes is None:
            raw = self.data if self.is_bound else {}
            takes = {h.pk for h in self.optional if raw.get(f"takes_{h.pk}") in ("on", "true", "1", "True")}
        self.takes = set(takes)
        for head in self.optional:
            self.fields[f"takes_{head.pk}"].initial = head.pk in self.takes
        self.standard = standard_lines(year, school_class, self.takes)
        start = start or {}
        if can_agree:
            for line in self.standard:
                head = line["head"]
                self.fields[f"agreed_{head.pk}"] = forms.DecimalField(
                    label=_("Agreed %(fee)s for the year (₹)") % {"fee": head.name}, max_digits=12, decimal_places=2,
                    min_value=Decimal("0"), required=False, initial=start.get(head.pk, line["standard"]),
                    widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off", "size": 10,
                                                  "aria-label": _("Agreed %(fee)s for the year (₹)") % {"fee": head.name},
                                                  "data-standard": f"{line['standard']:.2f}", "data-agreed": head.pk}))
        if not self.standard:
            self.fields.pop("reason_kind")
            self.fields.pop("reason")
        elif not can_agree:
            self.fields.pop("reason_kind")
            self.fields.pop("reason")

    def agreed_map(self):
        """{head id: agreed amount}. Before the form is checked (the live fee table) the typed values are read as they are."""
        if not self.can_agree:
            return {}
        out = {}
        for line in self.standard:
            name = f"agreed_{line['head'].pk}"
            if hasattr(self, "cleaned_data"):
                value = self.cleaned_data.get(name)
            else:
                raw = str(self.data.get(name, "") if self.is_bound else "").replace(",", "").replace("₹", "").strip()
                try:
                    value = Decimal(raw) if raw else None
                except ArithmeticError:
                    value = None
                if value is None and not self.is_bound:
                    value = self.fields[name].initial
            if value is not None:
                out[line["head"].pk] = value
        return out

    def lines(self):
        from .agreements import with_agreed

        return with_agreed(self.standard, self.agreed_map())

    def takes_heads(self):
        return [h for h in self.optional if h.pk in self.takes]

    def clean(self):
        cleaned = super().clean()
        from .agreements import totals

        if self.can_agree and self.standard and totals(self.lines())["differs"]:
            if not cleaned.get("reason_kind"):
                self.add_error("reason_kind", _("The agreed fee differs from the standard fee: please choose why."))
            if not (cleaned.get("reason") or "").strip():
                self.add_error("reason", _("Please write a few words about why."))
        return cleaned


class AgreedFeeRuleForm(forms.Form):
    approve_up_to = forms.DecimalField(
        label=_("Takes effect at once up to (₹ less for one student in a year)"), max_digits=12, decimal_places=2,
        min_value=Decimal("0"),
        help_text=_("₹0 means every lower fee waits for approval. A fee higher than the standard always waits."))
    effective_from = DateDMYField(label=_("From"))

    def clean_effective_from(self):
        from .models import AgreedFeeRule

        day = self.cleaned_data["effective_from"]
        if AgreedFeeRule.objects.filter(effective_from=day).exists():
            raise forms.ValidationError(_("There is already a rule starting on this date."))
        return day
