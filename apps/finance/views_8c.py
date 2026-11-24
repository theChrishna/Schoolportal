"""The daily cash close (hand over, count), bank deposits and "Today's money"."""

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views import View

from apps.core import same_person
from apps.core.fields import DateDMYField
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.core.templatetags.display import inr

from . import cash
from .forms import CountForm, DepositForm, HandOverForm
from .models import CashClose, Deposit
from .services import NotAllowed

CONFIRM = "scholarships/confirm.html"


# --- 1. Hand over my cash ----------------------------------------------------------------------------------------


class HandOverView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FINANCE_CASH_CLOSE_SUBMIT

    def _page(self, request, form):
        return render(request, "finance/hand_over.html", {"form": form, "held": cash.not_handed_over(request.user)})

    def get(self, request):
        return self._page(request, HandOverForm())

    def post(self, request):
        form = HandOverForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form)
        d = form.cleaned_data
        held, errors = cash.check_handover(request.user, d["handed_over"], d["note"])
        if errors:
            for e in errors:
                form.add_error(None, e)
            return self._page(request, form)
        if step == "save":
            try:
                close = cash.hand_over(request=request, handed_over=d["handed_over"], note=d["note"])
            except NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form)
            messages.success(request, _("Handed over. Give the cash and the cheques to the accountant with this slip."))
            return redirect("finance:cash_close", pk=close.pk)
        lines = [_("Cash expected: %(e)s (%(n)s receipts%(refunds)s).") % {
                     "e": inr(held["expected"]), "n": len(held["cash"]),
                     "refunds": (_(", less %(r)s cash refunds paid out") % {"r": inr(held["cash_out"])}) if held["refunds"] else ""},
                 _("Cash you are handing over: %(h)s.") % {"h": inr(d["handed_over"])}]
        if d["handed_over"] != held["expected"]:
            lines.append(cash.difference_words(d["handed_over"] - held["expected"]) + " " + _("Note: %(n)s") % {"n": d["note"]})
        if held["cheques"]:
            lines.append(_("Also %(n)s cheques or DDs, %(t)s in all.") % {"n": len(held["cheques"]), "t": inr(held["cheque_total"])})
        lines.append(_("After this, these cash receipts can no longer be cancelled."))
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "lines": lines,
                                         "yes_label": _("Yes, hand over the cash")})


class CloseSlipView(InstitutePermissionRequiredMixin, View):
    """The handover slip (printable). The person who handed over, or anyone who counts cash, can see it."""

    permission_required = Perm.FINANCE_CASH_CLOSE_SUBMIT

    def get(self, request, pk):
        close = get_object_or_404(CashClose.objects.select_related("handed_by", "counted_by", "deposit__account"), pk=pk)
        if close.handed_by_id != request.user.pk and not request.tenant.can(Perm.FINANCE_CASH_CLOSE_VERIFY):
            deny(request, "cash close of another person")
        payments = close.payments.select_related("student", "receipt").order_by("recorded_at")
        return render(request, "finance/cash_close.html", {
            "close": close, "cash_payments": [p for p in payments if p.kind == "cash"],
            "cheques": [p for p in payments if p.kind != "cash"], "refunds": close.refunds.select_related("student"),
            "difference": cash.difference_words(close.difference) if close.difference is not None else "",
            "can_count": (request.tenant.can(Perm.FINANCE_CASH_CLOSE_VERIFY)
                          and cash.count_refusal(close, request.user, on_purpose=True) is None)})


# --- 2. Count it -------------------------------------------------------------------------------------------------


class Verify(InstitutePermissionRequiredMixin):
    permission_required = Perm.FINANCE_CASH_CLOSE_VERIFY


class CloseListView(Verify, View):
    def get(self, request):
        qs = CashClose.objects.select_related("handed_by", "counted_by", "deposit__account")
        return render(request, "finance/cash_closes.html", {
            "submitted": qs.filter(status=CashClose.Status.SUBMITTED).order_by("submitted_at"),
            "counted": qs.filter(status=CashClose.Status.COUNTED).order_by("counted_at"),
            "deposits": Deposit.objects.select_related("account", "made_by")[:30],
            "may_count_own": same_person.may_go_past(request.user)})


class CountView(Verify, View):
    def _close(self, pk):
        return get_object_or_404(CashClose.objects.select_related("handed_by"), pk=pk)

    def _form(self, request, close, data=None):
        form = CountForm(data)
        if cash.own_close(close, request.user) and same_person.may_go_past(request.user):
            form.fields[same_person.FIELD] = same_person.field()  # full access mode (apps/core/same_person.py)
        return form

    def _page(self, request, form, close):
        warnings = [_("You handed over this cash yourself. This needs a different person. You are in full access mode, "
                      "so you may still count it yourself. It is written to the activity log.")
                    ] if same_person.FIELD in form.fields else []
        return render(request, "form_page.html", {"warnings": warnings,
            "form": form, "back_url": reverse("finance:cash_closes"), "submit": _("Check"),
            "title": _("Count the cash from %(who)s") % {"who": close.handed_by.email},
            "intro": [_("Handed over on %(d)s.") % {"d": timezone.localtime(close.submitted_at).strftime("%d-%m-%Y %H:%M")},
                      _("Expected: %(e)s. They wrote that they hand over %(h)s.") % {"e": inr(close.expected), "h": inr(close.handed_over)},
                      _("Count the cash yourself and write what you counted.")]})

    def get(self, request, pk):
        close = self._close(pk)
        refusal = cash.count_refusal(close, request.user, on_purpose=True)
        if refusal:
            messages.error(request, refusal)
            return redirect("finance:cash_closes")
        return self._page(request, self._form(request, close), close)

    def post(self, request, pk):
        close = self._close(pk)
        form = self._form(request, close, request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, close)
        d = form.cleaned_data
        if same_person.FIELD in form.fields and not d[same_person.FIELD]:
            form.add_error(same_person.FIELD, _("Tick this box to count cash you handed over yourself."))
            return self._page(request, form, close)
        difference = d["counted"] - close.expected
        if difference and not d["note"].strip():
            form.add_error("note", _("The counted cash is different from what was expected. Write a note to say why."))
            return self._page(request, form, close)
        if step == "save":
            try:
                cash.count(request=request, close=close, counted=d["counted"], note=d["note"],
                           on_purpose=d.get(same_person.FIELD, False))
            except NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, close)
            messages.success(request, _("Counted. %(diff)s") % {"diff": cash.difference_words(difference)})
            return redirect("finance:cash_closes")
        lines = [_("Expected: %(e)s. Counted: %(c)s.") % {"e": inr(close.expected), "c": inr(d["counted"])},
                 cash.difference_words(difference)]
        if difference:
            lines += [_("The difference is written in the money book as “Cash short or over”."), _("Note: %(n)s") % {"n": d["note"]}]
        return render(request, CONFIRM, {"title": _("Is this right?"), "form": form, "lines": lines,
                                         "yes_label": _("Yes, the cash is counted")})


# --- 3. Pay it into the bank -------------------------------------------------------------------------------------


class DepositView(Verify, View):
    def _page(self, request, form, chosen):
        return render(request, "finance/deposit.html", {"form": form, "closes": cash.waiting_to_deposit(), "chosen": chosen})

    def get(self, request):
        return self._page(request, DepositForm(), {str(c.pk) for c in cash.waiting_to_deposit()})

    def post(self, request):
        form = DepositForm(request.POST)
        chosen = set(request.POST.getlist("close"))
        closes = [c for c in cash.waiting_to_deposit() if str(c.pk) in chosen]
        step = request.POST.get("step")
        if not closes:
            form.add_error(None, _("Tick at least one counted handover."))
        if not form.is_valid() or step == "edit":
            return self._page(request, form, chosen)
        d = form.cleaned_data
        if step == "save":
            try:
                dep = cash.deposit(request=request, closes=closes, account=d["account"], deposited_on=d["day"],
                                   slip_number=d["slip_number"])
            except NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, chosen)
            messages.success(request, _("%(t)s was paid into %(a)s.") % {"t": inr(dep.total), "a": dep.account})
            return redirect("finance:cash_closes")
        total = sum((c.counted for c in closes), Decimal(0))
        return render(request, "finance/deposit_check.html", {
            "form": form, "closes": closes, "total": total})


# --- Today's money ------------------------------------------------------------------------------------------------


class TodayView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FINANCE_TODAY
    http_method_names = ["get", "head", "options"]  # viewing only

    def get(self, request):
        try:
            day = DateDMYField(required=False).clean(request.GET.get("day", "")) or timezone.localdate()
        except ValidationError:
            day = timezone.localdate()
        summary = cash.today_summary(day)
        # Live refresh only shows: this view only reads (GET), and changes nothing.
        return live_list(request, "finance/today.html", "finance/_today_results.html", {"day": day, **summary},
                         found=_("Collected on %(d)s: %(t)s") % {"d": day.strftime("%d-%m-%Y"), "t": inr(summary["total"])},
                         heading=_("Money on %(d)s") % {"d": day.strftime("%d-%m-%Y")})
