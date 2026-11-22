"""Cheques cleared or bounced, cancelling receipts, using extra money for other instalments, and refunds."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from apps.core.templatetags.display import inr
from apps.students.models import Student

from . import services
from .forms import BounceForm, ClearForm, NoteForm, ReasonForm, RefundAskForm, RefundPayForm
from .models import Payment, Receipt, Refund

CONFIRM = "scholarships/confirm.html"  # the two-step "Is this right?" page (hidden fields, Yes / No)


def _fees_tab(student):
    return f"{reverse('students:detail', args=[student.pk])}?tab=fees"


def _form_page(request, form, title, back_url, submit, intro=(), danger=False):
    return render(request, "form_page.html", {"form": form, "title": title, "back_url": back_url, "submit": submit,
                                              "intro": list(intro), "danger": danger})


# --- Cheques and DDs waiting to clear ----------------------------------------------------------------------------


class ChequesView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FINANCE_CHEQUES

    def get(self, request):
        waiting = (Payment.objects.filter(status=Payment.Status.WAITING).select_related("student", "receipt", "collected_by")
                   .order_by("received_on", "pk"))
        recent = (Payment.objects.filter(status__in=[Payment.Status.CLEARED, Payment.Status.BOUNCED])
                  .select_related("student", "receipt").order_by("-settled_on", "-pk")[:50])
        return render(request, "finance/cheques.html", {"waiting": waiting, "recent": recent,
                                                        "total": sum((p.amount for p in waiting), 0)})


class ChequeSettleView(InstitutePermissionRequiredMixin, View):
    """Cleared (into a bank account) or bounced (the student owes it again)."""

    permission_required = Perm.FINANCE_CHEQUES
    bounce = False

    def _payment(self, pk):
        return get_object_or_404(Payment.objects.select_related("student", "receipt"), pk=pk, status=Payment.Status.WAITING)

    def _describe(self, p):
        return _("%(kind)s %(number)s of %(amount)s from %(bank)s, dated %(date)s — %(name)s (%(adm)s), receipt %(receipt)s") % {
            "kind": p.get_kind_display(), "number": p.cheque_number, "amount": inr(p.amount), "bank": p.bank_name,
            "date": p.cheque_date.strftime("%d-%m-%Y") if p.cheque_date else "—", "name": p.student.full_name,
            "adm": p.student.admission_number, "receipt": p.receipt.display_number}

    def _page(self, request, form, payment):
        if self.bounce:
            return _form_page(request, form, _("The cheque or DD bounced"), reverse("finance:cheques"), _("Check"),
                              [self._describe(payment), _("The amount will be owed again. The receipt stays, marked as bounced.")],
                              danger=True)
        return _form_page(request, form, _("The cheque or DD has cleared"), reverse("finance:cheques"), _("Check"),
                          [self._describe(payment)])

    def get(self, request, pk):
        return self._page(request, (BounceForm if self.bounce else ClearForm)(), self._payment(pk))

    def post(self, request, pk):
        payment = self._payment(pk)
        form = (BounceForm if self.bounce else ClearForm)(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, payment)
        d = form.cleaned_data
        if step == "save":
            try:
                if self.bounce:
                    services.bounce_cheque(request=request, payment=payment, bounced_on=d["day"], reason=d["reason"])
                    messages.success(request, _("Marked as bounced. %(name)s owes %(amount)s again.") % {
                        "name": payment.student.full_name, "amount": inr(payment.amount)})
                else:
                    services.clear_cheque(request=request, payment=payment, account=d["account"], cleared_on=d["day"])
                    messages.success(request, _("Marked as cleared."))
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, payment)
            return redirect("finance:cheques")
        if self.bounce:
            lines = [self._describe(payment), _("Bounced on %(d)s: %(r)s") % {"d": d["day"].strftime("%d-%m-%Y"), "r": d["reason"]},
                     _("%(name)s will owe %(amount)s again.") % {"name": payment.student.full_name, "amount": inr(payment.amount)}]
            yes = _("Yes, mark it as bounced")
        else:
            lines = [self._describe(payment), _("Cleared on %(d)s into %(a)s.") % {"d": d["day"].strftime("%d-%m-%Y"), "a": d["account"]}]
            yes = _("Yes, mark it as cleared")
        return render(request, CONFIRM, {"title": _("Is this right?"), "lines": lines, "form": form, "yes_label": yes,
                                         "danger": self.bounce})


# --- Cancel a receipt ---------------------------------------------------------------------------------------------


class ReceiptCancelView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_RECEIPT_CANCEL

    def _receipt(self, pk):
        return get_object_or_404(Receipt.objects.select_related("payment__student"), pk=pk)

    def _page(self, request, form, receipt):
        p = receipt.payment
        return _form_page(request, form, _("Cancel receipt %(n)s") % {"n": receipt.display_number},
                          reverse("finance:receipt", args=[receipt.pk]), _("Check"), [
                              _("%(amount)s by %(kind)s from %(name)s (%(adm)s) on %(d)s.") % {
                                  "amount": inr(p.amount), "kind": p.get_kind_display(), "name": p.student.full_name,
                                  "adm": p.student.admission_number, "d": p.received_on.strftime("%d-%m-%Y")},
                              _("Use this when the receipt was made by mistake (wrong student, wrong amount). The receipt "
                                "stays visible, marked CANCELLED, and the student owes the amount again.")], danger=True)

    def get(self, request, pk):
        receipt = self._receipt(pk)
        refusal = services.cancel_refusal(receipt)
        if refusal:
            messages.error(request, refusal)
            return redirect("finance:receipt", pk=receipt.pk)
        return self._page(request, ReasonForm(), receipt)

    def post(self, request, pk):
        receipt = self._receipt(pk)
        form = ReasonForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, receipt)
        if step == "save":
            try:
                services.cancel_receipt(request=request, receipt=receipt, reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("Receipt %(n)s was cancelled.") % {"n": receipt.display_number})
            return redirect("finance:receipt", pk=receipt.pk)
        p = receipt.payment
        return render(request, CONFIRM, {
            "title": _("Is this right?"), "form": form, "danger": True, "yes_label": _("Yes, cancel the receipt"),
            "lines": [_("Cancel receipt %(n)s: %(amount)s from %(name)s.") % {"n": receipt.display_number, "amount": inr(p.amount),
                                                                              "name": p.student.full_name},
                      _("%(name)s will owe %(amount)s again.") % {"name": p.student.full_name, "amount": inr(p.amount)},
                      _("Why: %(r)s") % {"r": form.cleaned_data["reason"]}]})


# --- Money paid more than owed -------------------------------------------------------------------------------------


class MoveExtraView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_MOVE_PAID

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return render(request, "finance/move_extra.html", {"student": student, "plan": services.plan_move(student),
                                                           "extra": services.extra_total(student)})

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        try:
            plan = services.move_extra(request=request, student=student)
        except services.NotAllowed as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, _("%(amount)s was used for other instalments.") % {"amount": inr(plan["amount"])})
        return redirect(_fees_tab(student))


class RefundAskView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_REFUND_ASK

    def _page(self, request, form, student):
        return _form_page(request, form, _("Ask for a refund: %(name)s") % {"name": student.full_name}, _fees_tab(student),
                          _("Check"), [_("Paid more than owed: %(extra)s. Up to %(room)s can be asked for.") % {
                              "extra": inr(services.extra_total(student)), "room": inr(services.refund_room(student))},
                              _("The chairman or head approves it. Then it is paid out and a refund note is printed.")])

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return self._page(request, RefundAskForm(initial={"amount": services.refund_room(student)}), student)

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = RefundAskForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, student)
        d = form.cleaned_data
        if step == "save":
            try:
                services.ask_refund(request=request, student=student, amount=d["amount"], reason=d["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, student)
            messages.success(request, _("The refund is waiting for approval by the chairman or head."))
            return redirect(_fees_tab(student))
        return render(request, CONFIRM, {
            "title": _("Is this right?"), "form": form, "yes_label": _("Yes, ask for this refund"),
            "lines": [_("Give back %(amount)s to %(name)s (%(adm)s).") % {"amount": inr(d["amount"]), "name": student.full_name,
                                                                         "adm": student.admission_number},
                      _("Why: %(r)s") % {"r": d["reason"]}]})


class RefundListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_REFUND_ASK

    def get(self, request):
        qs = Refund.objects.select_related("student", "asked_by", "decided_by", "account")
        return render(request, "finance/refunds.html", {
            "asked": qs.filter(status=Refund.Status.ASKED), "approved": qs.filter(status=Refund.Status.APPROVED),
            "done": qs.filter(status__in=[Refund.Status.PAID, Refund.Status.REFUSED])[:100],
            "can_approve": request.tenant.can(Perm.FEES_APPROVE)})


class RefundDecideView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_APPROVE

    def _page(self, request, refund, form):
        return render(request, "finance/refund_decide.html", {"r": refund, "form": form,
                                                              "extra": services.extra_total(refund.student)})

    def get(self, request, pk):
        return self._page(request, get_object_or_404(Refund.objects.select_related("student", "asked_by"), pk=pk), NoteForm())

    def post(self, request, pk):
        refund = get_object_or_404(Refund.objects.select_related("student"), pk=pk)
        form = NoteForm(request.POST)
        if form.is_valid():
            approve = request.POST.get("decision") == "approve"
            try:
                services.decide_refund(request=request, refund=refund, approve=approve, note=form.cleaned_data["note"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The refund was approved. The accountant can now pay it out.") if approve
                                 else _("The refund was refused."))
                return redirect("finance:refunds")
        return self._page(request, refund, form)


class RefundPayView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_REFUND_ASK

    def _refund(self, pk):
        return get_object_or_404(Refund.objects.select_related("student"), pk=pk, status=Refund.Status.APPROVED)

    def _page(self, request, form, refund):
        return _form_page(request, form, _("Pay out the refund: %(name)s") % {"name": refund.student.full_name},
                          reverse("finance:refunds"), _("Check"),
                          [_("%(amount)s, approved. Why: %(r)s") % {"amount": inr(refund.amount), "r": refund.reason}])

    def get(self, request, pk):
        return self._page(request, RefundPayForm(), self._refund(pk))

    def post(self, request, pk):
        refund = self._refund(pk)
        form = RefundPayForm(request.POST)
        step = request.POST.get("step")
        if not form.is_valid() or step == "edit":
            return self._page(request, form, refund)
        d = form.cleaned_data
        if step == "save":
            try:
                refund = services.pay_refund(request=request, refund=refund, account=d["account"], paid_on=d["day"],
                                             reference=d["reference"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, form, refund)
            return redirect("finance:refund_note", pk=refund.pk)
        return render(request, CONFIRM, {
            "title": _("Is this right?"), "form": form, "yes_label": _("Yes, the money was paid out"),
            "lines": [_("%(amount)s to %(name)s (%(adm)s) from %(account)s on %(d)s.") % {
                "amount": inr(refund.amount), "name": refund.student.full_name, "adm": refund.student.admission_number,
                "account": d["account"], "d": d["day"].strftime("%d-%m-%Y")},
                _("A numbered refund note will be ready to print.")]})


class RefundNoteView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_REFUND_ASK

    def get(self, request, pk):
        from .models import ReceiptDetails

        refund = get_object_or_404(Refund.objects.select_related("student", "account", "paid_by", "decided_by"),
                                   pk=pk, status=Refund.Status.PAID)
        return render(request, "finance/refund_note.html", {
            "r": refund, "details": ReceiptDetails.objects.first(), "in_words": services.in_words(refund.amount)})
