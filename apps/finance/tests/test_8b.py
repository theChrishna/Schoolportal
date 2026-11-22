import datetime
from decimal import Decimal

from django.db.models import Sum
from django.test import RequestFactory
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.fees.models import Concession
from apps.finance import services
from apps.finance.models import Allocation, LedgerEntry, MoneyAccount, Payment, Receipt, Refund

from .test_collect import CollectBase

D = Decimal


class MoneyBase(CollectBase):
    def setUp(self):
        super().setUp()
        with tenant_scope(self.w.a):
            self.bank = MoneyAccount.objects.create(kind=MoneyAccount.Kind.BANK, name="Fake current account",
                                                    bank_name="Fake Bank", last_digits="1234")

    def cheque(self, amount="5000"):
        self.collect(self.cashier, self.asha, amount=amount, kind="cheque", received_on="05-08-2026", cheque_number="111222",
                     cheque_date="04-08-2026", bank_name="Fake Bank")
        with tenant_scope(self.w.a):
            return Payment.objects.latest("pk")

    def as_accountant(self):
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def balance(self, kind):
        with tenant_scope(self.w.a):
            return services.balance(MoneyAccount.objects.get(kind=kind) if kind != "bank" else self.bank)

    def allocations_add_up(self):
        """Every payment's allocations add up to its amount, less refunds, less cancellations and bounces."""
        with tenant_scope(self.w.a):
            for p in Payment.objects.all():
                net = p.allocations.aggregate(t=Sum("amount"))["t"] or D(0)
                refunded = -(p.allocations.filter(refund__isnull=False).aggregate(t=Sum("amount"))["t"] or D(0))
                expected = D(0) if p.status in (Payment.Status.CANCELLED, Payment.Status.BOUNCED) else p.amount - refunded
                self.assertEqual(net, expected, p)


class ChequeTests(MoneyBase):
    def test_cleared_cheque_moves_money_to_the_bank(self):
        payment = self.cheque()
        self.as_accountant()
        url = reverse("finance:cheque_clear", args=[payment.pk])
        check = self.client.post(url, {"account": self.bank.pk, "day": "09-08-2026", "step": "check"})
        self.assertContains(check, "Cleared on 09-08-2026 into Fake current account (…1234).")
        self.client.post(url, {"account": self.bank.pk, "day": "09-08-2026", "step": "save"})
        self.assertEqual(self.balance(MoneyAccount.Kind.CHEQUES), D("0"))
        self.assertEqual(self.balance("bank"), D("5000"))
        self.assertEqual(self.owed(self.asha), D("15000"))

    def test_bounced_cheque_is_owed_again_and_the_receipt_says_so(self):
        payment = self.cheque()
        self.as_accountant()
        url = reverse("finance:cheque_bounce", args=[payment.pk])
        self.client.post(url, {"day": "09-08-2026", "reason": "Funds insufficient", "step": "save"})
        self.assertEqual(self.owed(self.asha), D("20000"))
        self.assertEqual(self.balance(MoneyAccount.Kind.CHEQUES), D("0"))
        receipt = self.client.get(reverse("finance:receipt", args=[payment.receipt.pk]))
        self.assertContains(receipt, "CHEQUE/DD BOUNCED")
        self.assertContains(receipt, "Funds insufficient")
        self.allocations_add_up()
        self.assertTrue(AuditEvent.objects.filter(action="cheque_bounced").exists())

    def test_cashier_cannot_mark_cheques_or_record_bank_payments(self):
        payment = self.cheque()
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("finance:cheque_clear", args=[payment.pk])).status_code, 403)
        page = self.client.get(reverse("finance:collect", args=[self.asha.pk]))
        self.assertNotContains(page, "UPI to the bank account")
        self.collect(self.cashier, self.asha, amount="100", kind="upi", reference="UTR1")
        with tenant_scope(self.w.a):
            self.assertFalse(Payment.objects.filter(kind="upi").exists())


class BankPaymentTests(MoneyBase):
    def test_accountant_records_upi_into_a_bank_account_and_a_reference_is_used_once(self):
        data = {"amount": "3000", "kind": "upi", "received_on": "08-08-2026", "account": self.bank.pk, "reference": "UTR998877"}
        self.collect(self.w.accountant_both, self.asha, **data)
        self.assertEqual(self.balance("bank"), D("3000"))
        with tenant_scope(self.w.a):
            self.assertEqual(Payment.objects.get().status, Payment.Status.RECEIVED)
        again = self.collect(self.w.accountant_both, self.bina, **data)
        self.assertContains(again, "This reference number is already on receipt A/2026-27/00001")


class CancelTests(MoneyBase):
    def test_cancelled_receipt_stays_visible_and_the_money_is_owed_again(self):
        self.collect(self.cashier, self.asha, amount="4000")
        with tenant_scope(self.w.a):
            receipt = Receipt.objects.get()
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("finance:receipt_cancel", args=[receipt.pk])).status_code, 403)
        self.as_accountant()
        url = reverse("finance:receipt_cancel", args=[receipt.pk])
        self.assertContains(self.client.post(url, {"reason": "", "step": "check"}), "Please fill this in.")
        self.client.post(url, {"reason": "Wrong student", "step": "save"})
        with tenant_scope(self.w.a):
            receipt.refresh_from_db()
            self.assertTrue(receipt.is_cancelled)
        self.assertEqual(self.owed(self.asha), D("20000"))
        self.assertEqual(self.balance(MoneyAccount.Kind.CASH), D("0"))
        page = self.client.get(reverse("finance:receipt", args=[receipt.pk]))
        self.assertContains(page, "CANCELLED")
        self.assertContains(page, "Wrong student")
        self.allocations_add_up()

    def test_cleared_cheque_cannot_be_cancelled(self):
        payment = self.cheque()
        with tenant_scope(self.w.a):
            request = RequestFactory().post("/")
            request.user = self.w.head_a
            services.clear_cheque(request=request, payment=payment, account=self.bank, cleared_on=datetime.date(2026, 8, 9))
            self.assertIn("refund", services.cancel_refusal(Payment.objects.get(pk=payment.pk).receipt))


class ExtraMoneyTests(MoneyBase):
    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="10000")  # pays the first instalment in full
        # A 50% tuition concession afterwards: the first instalment is now paid 5,000 more than it costs.
        self.client.force_login(self.w.head_a)
        self.client.post(reverse("fees:concession_ask", args=[self.asha.pk]),
                         {"year": self.year.pk, "kind": "sibling", "head": self.tuition.pk, "percent": "50",
                          "reason": "Fake sister", "step": "save"})
        with tenant_scope(self.w.a):
            concession = Concession.objects.get()
        self.client.post(reverse("fees:concession_decide", args=[concession.pk]), {"decision": "approve"})

    def test_extra_money_shows_and_can_pay_the_next_instalment(self):
        with tenant_scope(self.w.a):
            self.assertEqual(services.extra_total(self.asha), D("5000"))
        tab = self.client.get(reverse("students:detail", args=[self.asha.pk]), {"tab": "fees"})
        self.assertContains(tab, "has paid ₹5,000.00 more than is now owed")
        self.as_accountant()
        self.client.post(reverse("finance:move_extra", args=[self.asha.pk]))
        with tenant_scope(self.w.a):
            self.assertEqual(services.extra_total(self.asha), D("0"))
            self.assertEqual(Allocation.objects.filter(moved=True).count(), 2)
        self.assertEqual(self.owed(self.asha), D("0"))  # 10,000 left after the concession, all paid
        self.allocations_add_up()

    def test_refund_is_asked_approved_then_paid_out_with_a_numbered_note(self):
        self.as_accountant()
        too_much = self.client.post(reverse("finance:refund_ask", args=[self.asha.pk]),
                                    {"amount": "6000", "reason": "Fake", "step": "save"})
        self.assertContains(too_much, "only be up to what was paid more than owed")
        self.client.post(reverse("finance:refund_ask", args=[self.asha.pk]),
                         {"amount": "5000", "reason": "Concession after payment", "step": "save"})
        with tenant_scope(self.w.a):
            refund = Refund.objects.get()
        # The accountant cannot approve; the head can.
        self.assertEqual(self.client.get(reverse("finance:refund_decide", args=[refund.pk])).status_code, 403)
        self.client.force_login(self.w.head_a)
        self.client.post(reverse("finance:refund_decide", args=[refund.pk]), {"decision": "approve"})
        self.as_accountant()
        with tenant_scope(self.w.a):
            cash = services.system_account(MoneyAccount.Kind.CASH)
        response = self.client.post(reverse("finance:refund_pay", args=[refund.pk]),
                                    {"account": cash.pk, "day": "10-08-2026", "step": "save"})
        self.assertRedirects(response, reverse("finance:refund_note", args=[refund.pk]))
        with tenant_scope(self.w.a):
            refund.refresh_from_db()
            self.assertEqual((refund.status, refund.number), (Refund.Status.PAID, "A/R/2026-27/00001"))
            self.assertEqual(services.extra_total(self.asha), D("0"))
            self.assertEqual(LedgerEntry.objects.get(kind=LedgerEntry.Kind.REFUND).amount, D("-5000"))
        self.assertEqual(self.balance(MoneyAccount.Kind.CASH), D("5000"))
        self.assertContains(self.client.get(reverse("finance:refund_note", args=[refund.pk])), "Rupees five thousand only")
        self.allocations_add_up()
