from decimal import Decimal

from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.finance import services
from apps.finance.models import CashClose, LedgerEntry, MoneyAccount, Receipt

from .test_8b import MoneyBase

D = Decimal


class CashCloseBase(MoneyBase):
    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="3000")
        self.collect(self.cashier, self.bina, amount="2000")
        self.cheque(amount="1000")  # the cashier also took a cheque

    def hand_over(self, user, amount, step="save", note=""):
        self.client.force_login(user)
        return self.client.post(reverse("finance:hand_over"), {"handed_over": amount, "note": note, "step": step})

    def close(self):
        with tenant_scope(self.w.a):
            return CashClose.objects.latest("pk")


class HandOverTests(CashCloseBase):
    def test_cashier_hands_over_all_cash_with_the_cheques(self):
        page = self.client.get(reverse("finance:hand_over"))
        self.assertEqual(page.context["held"]["expected"], D("5000"))
        check = self.hand_over(self.cashier, "5000", step="check")
        self.assertContains(check, "Also 1 cheques or DDs, ₹1,000.00 in all.")
        self.hand_over(self.cashier, "5000")
        close = self.close()
        self.assertEqual((close.expected, close.handed_over, close.status), (D("5000"), D("5000"), CashClose.Status.SUBMITTED))
        with tenant_scope(self.w.a):
            self.assertEqual(close.payments.count(), 3)
        self.assertContains(self.client.get(reverse("finance:hand_over")), "You have nothing to hand over")

    def test_handing_over_a_different_amount_needs_a_note(self):
        self.assertContains(self.hand_over(self.cashier, "4900"), "Write a note to say why.")
        self.hand_over(self.cashier, "4900", note="₹100 given as change, to be returned")
        self.assertEqual(self.close().handed_over, D("4900"))

    def test_handed_over_cash_receipt_cannot_be_cancelled_use_a_refund(self):
        self.hand_over(self.cashier, "5000")
        with tenant_scope(self.w.a):
            receipt = Receipt.objects.filter(payment__kind="cash").first()
            refusal = services.cancel_refusal(receipt)
        self.assertIn("can no longer be cancelled", refusal)
        self.assertIn("use a refund", refusal)
        self.as_accountant()
        page = self.client.get(reverse("finance:receipt_cancel", args=[receipt.pk]), follow=True)
        self.assertContains(page, "use a refund on the student")
        self.assertNotContains(self.client.get(reverse("finance:receipt", args=[receipt.pk])), "Cancel this receipt")


class CountAndDepositTests(CashCloseBase):
    def setUp(self):
        super().setUp()
        self.hand_over(self.cashier, "5000")

    def count(self, user, counted, note="", step="save"):
        self.client.force_login(user)
        if user == self.w.accountant_both:
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        return self.client.post(reverse("finance:cash_count", args=[self.close().pk]),
                                {"counted": counted, "note": note, "step": step})

    def cash_balance(self):
        return self.balance(MoneyAccount.Kind.CASH)

    def test_a_difference_needs_a_note_and_is_recorded_in_the_money_book(self):
        check = self.count(self.w.accountant_both, "4800", step="check")
        self.assertContains(check, "Write a note to say why.")
        check = self.count(self.w.accountant_both, "4800", note="Short by 200", step="check")
        self.assertContains(check, "₹200.00 less than expected (cash short).")
        self.count(self.w.accountant_both, "4800", note="Short by 200")
        close = self.close()
        self.assertEqual((close.status, close.counted, close.difference), (CashClose.Status.COUNTED, D("4800"), D("-200")))
        with tenant_scope(self.w.a):
            self.assertEqual(LedgerEntry.objects.get(kind=LedgerEntry.Kind.CASH_DIFFERENCE).amount, D("-200"))
        self.assertEqual(self.cash_balance(), D("4800"))  # matches the real cash now
        self.assertTrue(AuditEvent.objects.filter(action="cash_counted").exists())

    def test_deposit_moves_counted_cash_from_cash_in_hand_to_the_bank(self):
        self.count(self.w.accountant_both, "5000")
        data = {"close": self.close().pk, "account": self.bank.pk, "day": "10-08-2026", "slip_number": "SLIP-77"}
        check = self.client.post(reverse("finance:deposit"), {**data, "step": "check"})
        self.assertContains(check, "₹5,000.00 paid into Fake current account (…1234) on 10-08-2026, deposit slip SLIP-77.")
        self.client.post(reverse("finance:deposit"), {**data, "step": "save"})
        self.assertEqual(self.close().status, CashClose.Status.DEPOSITED)
        self.assertEqual(self.cash_balance(), D("0"))
        self.assertEqual(self.balance("bank"), D("5000"))

    def test_nobody_counts_their_own_cash(self):
        # The accountant collects and hands over cash; they cannot count it, the head (or another accountant) can.
        self.collect(self.w.accountant_both, self.asha, amount="700")
        self.hand_over(self.w.accountant_both, "700")
        own = self.close()
        self.assertEqual(own.handed_by, self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        refused = self.client.get(reverse("finance:cash_count", args=[own.pk]), follow=True)
        self.assertContains(refused, "someone else must count it")
        self.count(self.w.head_a, "700")
        self.assertEqual(self.close().counted_by, self.w.head_a)

    def test_cashier_cannot_count_or_deposit(self):
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("finance:cash_closes")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance:deposit")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance:today")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance:cash_close", args=[self.close().pk])).status_code, 200)  # own slip


class TodayTests(CashCloseBase):
    def test_todays_money_shows_collections_cash_held_and_cheques(self):
        self.collect(self.cashier, self.asha, amount="500")  # collected after nothing was handed over yet
        self.as_accountant()
        page = self.client.get(reverse("finance:today"))
        self.assertEqual(page.context["total"], D("5500"))  # the cheque was received on 05-08, not today
        self.assertEqual(page.context["holding_total"], D("5500"))
        self.assertEqual(page.context["cheques_total"], D("1000"))
        self.assertContains(page, "cashier.a@example.test")
