from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.core import audit
from apps.core.fields import DateDMYField
from apps.core.live import is_live_request, live_list, suggestions
from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.core.templatetags.display import inr
from apps.students.models import Student
from apps.students.search import find_students
from apps.students.status import StudentStatus

from . import services
from .forms import BankAccountForm, CollectForm, ReceiptDetailsForm
from .models import MoneyAccount, Payment, Receipt, ReceiptDetails


class Collect(InstitutePermissionRequiredMixin):
    permission_required = Perm.FEES_COLLECT


def _guardian_name(student):
    link = student.guardian_links.select_related("guardian").order_by("-is_primary_contact", "pk").first()
    return link.guardian.full_name if link else ""


# --- Collect fees ----------------------------------------------------------------------------------------------------


class CollectSearchView(Collect, View):
    """One big search box. An exact admission number goes straight to the student."""

    def get(self, request):
        q = " ".join(request.GET.get("q", "").split())[:100]
        if is_live_request(request):
            # Suggestions while typing (same view, so the same permission and institute checks). They only
            # suggest: never a redirect, never a student opened by itself. Reading only, nothing is changed.
            return suggestions(request, find_students(q, limit=8) if len(q) >= 2 else [], pick="go")
        students = []
        if q:
            exact = Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).filter(admission_number__iexact=q)
            if exact.count() == 1:
                return redirect("finance:collect", pk=exact.get().pk)
            students = find_students(q, limit=30)
        nothing_yet = not Student.objects.exists()
        return render(request, "finance/collect_search.html", {"q": q, "students": students, "nothing_yet": nothing_yet})


class CollectView(Collect, View):
    def _page(self, request, student, form, **extra):
        lines = extra.pop("lines", None)
        if lines is None:
            lines = services.open_lines(student)
        today = timezone.localdate()
        from apps.fees.models import FeeAgreement

        from apps.academics.services import current_year
        from apps.fees import agreements
        from apps.fees.accounts import summary

        # Total payable, paid so far and balance for the current year (the Fees tab's figures). A total agreed at
        # admission that is still waiting: the cashier sees the balance if it is approved, and does not press for
        # the full fee structure.
        year = current_year()
        year_summary = summary(student, year) if year else None
        agreed_waiting = (FeeAgreement.objects.filter(student=student, status=FeeAgreement.Status.WAITING)
                          .select_related("year").first())
        balance_if = None
        if agreed_waiting is not None and agreed_waiting.year == year and year_summary is not None:
            balance_if = agreements.balance_if_approved(student, year, agreed_waiting, year_summary["balance"])
        return render(request, "finance/collect.html", {
            "student": student, "form": form, "lines": lines, **extra, "agreed_waiting": agreed_waiting,
            "year": year, "year_summary": year_summary, "balance_if_approved": balance_if,
            "after_admission": request.GET.get("after") == "admission" or request.POST.get("after") == "admission",
            "due_now": sum((l["owed"] for l in lines if l["due_date"] <= today), Decimal(0)),
            "not_yet_due": sum((l["owed"] for l in lines if l["due_date"] > today), Decimal(0)),
            "owed": sum((l["owed"] for l in lines), Decimal(0)),
        })

    def get(self, request, pk):
        student = get_object_or_404(Student.objects.with_class(), pk=pk)
        return self._page(request, student, CollectForm(initial={"paid_by": _guardian_name(student)},
                                                        allow_bank=request.tenant.can(Perm.FEES_COLLECT_BANK)))

    def post(self, request, pk):
        student = get_object_or_404(Student.objects.with_class(), pk=pk)
        form = CollectForm(request.POST, allow_bank=request.tenant.can(Perm.FEES_COLLECT_BANK))
        step = request.POST.get("step", "check")
        if not form.is_valid() or step == "edit":
            return self._page(request, student, form)
        d = form.cleaned_data
        today = timezone.localdate()
        received_on = today if d["kind"] == Payment.Kind.CASH else (d["received_on"] or today)
        chosen = None
        if request.POST.get("chosen") == "1":
            chosen = {}
            for key, value in request.POST.items():
                if key.startswith("line_") and value.strip():
                    try:
                        chosen[key[5:]] = Decimal(value.replace(",", "").strip())
                    except InvalidOperation:
                        form.add_error(None, _("Write each amount in figures, for example 1500."))
                        return self._page(request, student, form, choosing=True)
        args = {"student": student, "amount": d["amount"], "kind": d["kind"], "received_on": received_on, "chosen": chosen,
                "cheque_number": d["cheque_number"], "cheque_date": d["cheque_date"], "bank_name": d["bank_name"],
                "account": d.get("account"), "reference": d.get("reference", "")}
        plan, errors = services.check_payment(**args)
        if step == "choose" or (errors and chosen is not None):
            for e in errors:
                form.add_error(None, e)
            parts = dict((services.line_key(l), p) for l, p in plan["parts"])
            for line in plan["lines"]:
                line["part"] = (chosen or {}).get(services.line_key(line), parts.get(services.line_key(line), ""))
            return self._page(request, student, form, lines=plan["lines"], choosing=True)
        if errors:
            for e in errors:
                form.add_error(None, e)
            return self._page(request, student, form)
        if step == "save":
            try:
                receipt = services.record_payment(request=request, paid_by=d["paid_by"], **args)
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
                return self._page(request, student, form)
            after = "&after=admission" if request.POST.get("after") == "admission" else ""
            return redirect(f"{reverse('finance:receipt', args=[receipt.pk])}?new=1{after}")
        return render(request, "finance/collect_check.html", {
            "student": student, "form": form, "plan": plan, "received_on": received_on, "chosen": chosen,
            "after_admission": request.POST.get("after") == "admission",
            "kind_label": dict(Payment.Kind.choices)[d["kind"]]})


# --- Receipts ---------------------------------------------------------------------------------------------------------


def _receipt_or_404(request, pk):
    receipt = get_object_or_404(Receipt.objects.select_related("payment__student", "payment__collected_by", "issued_by",
                                                               "cancelled_by"), pk=pk)
    if not request.tenant.can(Perm.FINANCE_COLLECTIONS_ALL) and receipt.payment.collected_by_id != request.user.pk:
        deny(request, "receipt of another collector")  # the cashier sees only their own collections
    return receipt


def _receipt_context(request, receipt):
    payment = receipt.payment
    enrolment = payment.student.current_enrolment
    return {
        "receipt": receipt, "payment": payment, "student": payment.student,
        "allocations": services.receipt_lines(receipt),
        "in_words": services.in_words(payment.amount), "details": ReceiptDetails.objects.first(),
        "class_label": enrolment.label if enrolment else "",
        "owed_after": services.still_owed(payment.student),
        "can_print": request.tenant.can(Perm.FEES_COLLECT),
        "can_cancel": request.tenant.can(Perm.FEES_RECEIPT_CANCEL) and services.cancel_refusal(receipt) is None,
    }


class ReceiptView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.FEES_VIEW

    def get(self, request, pk):
        receipt = _receipt_or_404(request, pk)
        ctx = _receipt_context(request, receipt)
        ctx["new"] = request.GET.get("new") == "1"
        ctx["after_admission"] = request.GET.get("after") == "admission"  # the first payment of a new admission
        ctx["printed_before"] = receipt.prints.exists()
        return render(request, "finance/receipt.html", ctx)


class ReceiptPrintView(Collect, View):
    """
    Records one print (any print after the first is a "Duplicate copy").
    The receipt page calls this from the browser's "beforeprint" event (button, Ctrl+P or the menu),
    with beacon=1, and gets an empty answer. Without JavaScript the button posts here and gets the
    receipt page back, marked as printed.
    """

    def post(self, request, pk):
        receipt = _receipt_or_404(request, pk)
        services.log_print(request=request, receipt=receipt)
        if request.POST.get("beacon") == "1":
            return HttpResponse(status=204)
        ctx = _receipt_context(request, receipt)
        ctx["printed_before"] = True
        return render(request, "finance/receipt.html", ctx)


class CollectionsView(InstitutePermissionRequiredMixin, View):
    """My collections (cashier), or everyone's (accountant, head), for one day."""

    permission_required = Perm.FEES_COLLECT
    http_method_names = ["get", "head", "options"]  # viewing only

    def get(self, request):
        def read(name):
            try:
                return DateDMYField(required=False).clean(request.GET.get(name, ""))
            except Exception:
                return None

        day = read("day") or timezone.localdate()
        start, end = read("from"), read("to")
        if not (start and end and start <= end):
            start = end = day
        everyone = request.tenant.can(Perm.FINANCE_COLLECTIONS_ALL)
        receipts = (Receipt.objects.filter(payment__received_on__range=(start, end))
                    .select_related("payment__student", "payment__collected_by").order_by("number"))
        if not everyone:
            receipts = receipts.filter(payment__collected_by=request.user)
        valid = Payment.objects.filter(receipt__in=receipts, receipt__cancelled_at__isnull=True)
        by_kind = valid.values("kind").annotate(t=Sum("amount"), n=Count("id")).order_by("kind")
        kinds = dict(Payment.Kind.choices)
        receipts = list(receipts)
        total = valid.aggregate(t=Sum("amount"))["t"] or Decimal(0)
        d, e = start.strftime("%d-%m-%Y"), end.strftime("%d-%m-%Y")
        if end != start:
            heading = _("Collections from %(d)s to %(e)s") % {"d": d, "e": e}
        elif everyone:
            heading = _("Collections of %(d)s") % {"d": d}
        else:
            heading = _("My collections on %(d)s") % {"d": d}
        # Live refresh only shows: this view only reads (GET), and changes nothing.
        return live_list(request, "finance/collections.html", "finance/_collections_results.html", {
            "day": start, "end": end if end != start else None, "receipts": receipts, "everyone": everyone,
            "by_kind": [(kinds[r["kind"]], r["n"], r["t"]) for r in by_kind], "total": total},
            found=ngettext("%(n)s receipt, %(t)s in all", "%(n)s receipts, %(t)s in all", len(receipts))
            % {"n": len(receipts), "t": inr(total)},
            heading=heading)


# --- Data tools: receipt details and money accounts -----------------------------------------------------------------


class SetupFinance(InstitutePermissionRequiredMixin):
    permission_required = Perm.FINANCE_SETUP


class ReceiptDetailsView(SetupFinance, View):
    def _page(self, request, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("core:data_tools"), "submit": _("Save"),
            "title": _("Details printed on receipts"),
            "intro": [_("These are printed at the top of every fee receipt. Check them carefully.")]})

    def get(self, request):
        return self._page(request, ReceiptDetailsForm(instance=ReceiptDetails.objects.first()))

    def post(self, request):
        form = ReceiptDetailsForm(request.POST, instance=ReceiptDetails.objects.first() or ReceiptDetails())
        if form.is_valid():
            form.save()
            audit.record("receipt_details_saved", request=request, changes={"fields": form.changed_data})
            messages.success(request, _("The receipt details were saved."))
            return redirect("core:data_tools")
        return self._page(request, form)


class MoneyAccountsView(SetupFinance, View):
    def get(self, request):
        for kind in (MoneyAccount.Kind.CASH, MoneyAccount.Kind.CHEQUES):
            services.system_account(kind)
        accounts = list(MoneyAccount.objects.all())
        for a in accounts:
            a.balance = services.balance(a)
        return render(request, "finance/accounts.html", {
            "accounts": accounts, "has_bank": any(a.kind == MoneyAccount.Kind.BANK for a in accounts)})


class BankAccountEditView(SetupFinance, View):
    def _page(self, request, form, account):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("finance:accounts"), "submit": _("Save the bank account"),
            "title": _("Change the bank account") if account.pk else _("Add a bank account"),
            "intro": [_("Only the last 4 digits of the account number are kept, to tell accounts apart.")]})

    def get(self, request, pk=None):
        account = get_object_or_404(MoneyAccount, pk=pk, kind=MoneyAccount.Kind.BANK) if pk else MoneyAccount(kind=MoneyAccount.Kind.BANK)
        return self._page(request, BankAccountForm(instance=account), account)

    def post(self, request, pk=None):
        account = get_object_or_404(MoneyAccount, pk=pk, kind=MoneyAccount.Kind.BANK) if pk else MoneyAccount(kind=MoneyAccount.Kind.BANK)
        form = BankAccountForm(request.POST, instance=account)
        if form.is_valid():
            saved = form.save()
            audit.record("bank_account_saved", request=request, target=saved, changes={"fields": form.changed_data})
            messages.success(request, _("The bank account was saved."))
            return redirect("finance:accounts")
        return self._page(request, form, account)
