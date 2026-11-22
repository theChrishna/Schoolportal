import datetime
from decimal import Decimal
from unittest import mock

from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import grant, make_user
from apps.fees import accounts
from apps.fees.tests.test_fee_structure import FeeBase
from apps.finance import services
from apps.finance.models import Allocation, LedgerEntry, MoneyAccount, Payment, Receipt, ReceiptPrint

D = Decimal
TODAY = datetime.date(2026, 8, 10)  # FAKE "today" for the tests: after the first instalment (15-07-2026)


class CollectBase(FeeBase):
    """Tuition 20,000 a year in two instalments (15-07-2026 and 15-01-2027), charged to BA Year 1."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plan = self.add_plan()
        self.set_rates(self.plan, tuition="20000")
        self.charge("save")
        self.cashier = make_user("cashier.a@example.test")
        grant(self.cashier, Role.CASHIER, institute=self.w.a)

    def collect(self, user, student, step="save", **data):
        self.client.force_login(user)
        if user == self.w.accountant_both:
            self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        post = {"kind": "cash", "paid_by": "Fake Parent", "step": step, **data}
        return self.client.post(reverse("finance:collect", args=[student.pk]), post)

    def owed(self, student):
        with tenant_scope(self.w.a):
            return services.still_owed(student)


class CollectTests(CollectBase):
    def test_check_page_pays_oldest_first_and_saves_nothing(self):
        page = self.collect(self.cashier, self.asha, step="check", amount="12000")
        self.assertContains(page, "Tuition fee – First instalment (2026-27): ₹10,000.00")
        self.assertContains(page, "Tuition fee – Second instalment (2026-27): ₹2,000.00")
        self.assertContains(page, "Still to pay after this: ₹8,000.00")
        with tenant_scope(self.w.a):
            self.assertFalse(Payment.objects.exists())

    def test_save_makes_payment_allocations_ledger_and_numbered_receipt(self):
        response = self.collect(self.cashier, self.asha, amount="12000")
        with tenant_scope(self.w.a):
            receipt = Receipt.objects.get()
            self.assertRedirects(response, f"{reverse('finance:receipt', args=[receipt.pk])}?new=1")
            self.assertEqual(receipt.display_number, "A/2026-27/00001")
            self.assertEqual(sorted(Allocation.objects.values_list("amount", flat=True)), [D("2000"), D("10000")])
            cash = MoneyAccount.objects.get(kind=MoneyAccount.Kind.CASH)
            self.assertEqual(services.balance(cash), D("12000"))
            line = accounts.lines(self.asha, self.year)[0]
            self.assertEqual((line["paid"], line["owed"]), (D("10000"), D("0")))
        self.assertEqual(self.owed(self.asha), D("8000"))
        self.assertTrue(AuditEvent.objects.filter(action="fee_payment_received").exists())
        self.collect(self.cashier, self.asha, amount="1000")
        with tenant_scope(self.w.a):
            self.assertEqual(list(Receipt.objects.order_by("number").values_list("number", flat=True)), [1, 2])

    def test_numbers_start_again_in_april(self):
        self.assertEqual(services.financial_year(datetime.date(2027, 3, 31)), "2026-27")
        self.assertEqual(services.financial_year(datetime.date(2027, 4, 1)), "2027-28")

    def test_more_than_owed_is_refused(self):
        page = self.collect(self.cashier, self.asha, amount="20001")
        self.assertContains(page, "This is more than the student owes (₹20,000.00). Write ₹20,000.00 or less.")
        with tenant_scope(self.w.a):
            self.assertFalse(Payment.objects.exists())

    def test_choosing_the_instalments_must_add_up(self):
        with tenant_scope(self.w.a):
            second = accounts.lines(self.asha, self.year)[1]["charge_id"]
        bad = self.collect(self.cashier, self.asha, amount="5000", chosen="1", **{f"line_{second}": "4000"})
        self.assertContains(bad, "add up to ₹4,000.00, but ₹5,000.00 was received")
        self.collect(self.cashier, self.asha, amount="5000", chosen="1", **{f"line_{second}": "5000"})
        with tenant_scope(self.w.a):
            self.assertEqual(Allocation.objects.get().charge_id, second)

    def test_cash_rule_and_dates(self):
        self.assertContains(self.collect(self.cashier, self.asha, amount="5000", kind="cheque", received_on="15-08-2026"),
                            "cannot be in the future")
        with self.settings(CASH_LIMIT_PER_DAY=15000):
            self.collect(self.cashier, self.asha, amount="10000")
            page = self.collect(self.cashier, self.asha, amount="5000")
            self.assertContains(page, "not allowed by law")
        cheque = self.collect(self.cashier, self.asha, amount="5000", kind="cheque", received_on="01-08-2026")
        self.assertContains(cheque, "Write the cheque or DD number.")

    def test_cheque_lowers_what_is_owed_and_waits_to_clear(self):
        self.collect(self.cashier, self.asha, amount="5000", kind="dd", received_on="05-08-2026", cheque_number="123456",
                     cheque_date="04-08-2026", bank_name="Fake Bank")
        with tenant_scope(self.w.a):
            payment = Payment.objects.get()
            self.assertEqual((payment.status, payment.account.kind), (Payment.Status.WAITING, MoneyAccount.Kind.CHEQUES))
            receipt = payment.receipt
        self.assertEqual(self.owed(self.asha), D("15000"))
        page = self.client.get(reverse("finance:receipt", args=[receipt.pk]))
        self.assertContains(page, "Subject to the cheque/DD being cleared.")


class ReceiptTests(CollectBase):
    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="12500.50")
        with tenant_scope(self.w.a):
            self.receipt = Receipt.objects.get()

    def test_every_print_is_recorded_and_later_ones_are_duplicate_copies(self):
        page_url = reverse("finance:receipt", args=[self.receipt.pk])
        print_url = reverse("finance:receipt_print", args=[self.receipt.pk])
        first = self.client.get(page_url)
        self.assertContains(first, "Rupees twelve thousand five hundred and fifty paise only")
        self.assertContains(first, 'id="copy-mark" hidden')  # not printed yet: no "Duplicate copy"
        self.assertContains(first, "beforeprint")  # Ctrl+P and the browser menu are recorded too
        # The page records a print from the browser's before-print event (beacon=1).
        self.assertEqual(self.client.post(print_url, {"beacon": "1"}).status_code, 204)
        again = self.client.get(page_url)
        self.assertNotContains(again, 'id="copy-mark" hidden')  # shown: a later print is a duplicate copy
        self.assertContains(again, "Print again (duplicate copy)")
        # Without JavaScript the button posts and gets the receipt back.
        self.assertContains(self.client.post(print_url), "Duplicate copy")
        with tenant_scope(self.w.a):
            self.assertEqual(list(ReceiptPrint.objects.order_by("pk").values_list("duplicate", flat=True)), [False, True])

    def test_money_records_are_never_changed_or_deleted(self):
        with tenant_scope(self.w.a):
            entry, allocation, payment = LedgerEntry.objects.first(), Allocation.objects.first(), Payment.objects.get()
            for row in (entry, allocation):
                with self.assertRaises(PermissionError):
                    row.save()
                with self.assertRaises(PermissionError):
                    row.delete()
            payment.amount = D("1")
            with self.assertRaises(PermissionError):
                payment.save(update_fields=["amount"])
            with self.assertRaises(PermissionError):
                self.receipt.delete()

    def test_cashier_sees_only_their_own_collections(self):
        other = make_user("cashier.b@example.test")
        grant(other, Role.CASHIER, institute=self.w.a)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("finance:receipt", args=[self.receipt.pk])).status_code, 403)
        self.assertEqual(list(self.client.get(reverse("finance:collections")).context["receipts"]), [])
        self.assertEqual(self.client.get(reverse("fees:due")).status_code, 403)  # no fees due list for the cashier
        tab = self.client.get(reverse("students:detail", args=[self.asha.pk]), {"tab": "fees"})
        self.assertContains(tab, "No payments yet.")
        # The accountant sees everyone's.
        self.client.force_login(self.w.accountant_both)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})
        self.assertEqual(len(self.client.get(reverse("finance:collections")).context["receipts"]), 1)

    def test_fees_tab_due_list_and_statement_count_payments(self):
        tab = self.client.get(reverse("students:detail", args=[self.asha.pk]), {"tab": "fees"})
        self.assertContains(tab, self.receipt.display_number)
        self.client.force_login(self.w.head_a)
        due = self.client.get(reverse("fees:due"), {"by": "31-01-2027"})
        rows = {s.full_name: s.due for s in due.context["rows"]}
        self.assertEqual(rows["Asha Fakename"], D("7499.50"))
        statement = self.client.get(reverse("fees:statement", args=[self.asha.pk]))
        self.assertContains(statement, self.receipt.display_number)

    def test_amount_in_words(self):
        self.assertEqual(services.in_words(D("150000")), "Rupees one lakh fifty thousand only")
        self.assertEqual(services.in_words(D("21")), "Rupees twenty-one only")
        self.assertEqual(services.in_words(D("12500000")), "Rupees one crore twenty-five lakh only")

    def test_other_institute_sees_no_money(self):
        with tenant_scope(self.w.b):
            self.assertFalse(Payment.objects.exists())
            self.assertFalse(Receipt.objects.exists())
