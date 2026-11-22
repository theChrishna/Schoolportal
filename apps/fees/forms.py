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
