"""
Live search and live filters on every list (apps/core/live.py, templates/_live_*.html, static/js/live.js).

For every list: a live request goes through the same view as the full page, so a person from another institute,
or without the right role, can see or open nothing through the live results. Plus the rules that differ per screen:
Collect fees and the scholarship picker only suggest; money screens only show; dates refresh only when complete.
"""

import datetime
import re
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_exam, make_student, make_user, school_year
from apps.finance.tests.test_collect import CollectBase

LIVE = {"HTTP_HX_REQUEST": "true"}


class LiveCase(TestCase):
    def live(self, user, url, **params):
        self.client.force_login(user)
        return self.client.get(url, params, **LIVE)

    def assertResultsOnly(self, response):
        """A live answer is only the results part: never the page, never the form (so typing is never lost)."""
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<html")
        self.assertNotContains(response, 'id="live-filters"')
        self.assertIn("HX-Request", response["Vary"])

    def assertRefused(self, user, url, **params):
        response = self.live(user, url, **params)
        self.assertEqual(response.status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(url, params, **LIVE).status_code, 302)  # to the sign-in page


class LiveListsTests(LiveCase):
    """Lists without money: the other institute's records never show, and people without the role get nothing."""

    @classmethod
    def setUpTestData(cls):
        from apps.documents.models import DocumentType
        from apps.scholarships.models import Application, ExamCondition, Scheme
        from apps.scholarships.status import ConditionStatus
        from apps.staff.models import Holiday, Leave, LeaveType, LeaveYear, StaffMember
        from apps.students.models import Guardian, StudentGuardian

        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        cls.cashier = make_user("cashier.a@example.test")
        grant(cls.cashier, Role.CASHIER, institute=cls.w.a)
        cls.x_head = make_user("head.x@example.test")
        grant(cls.x_head, Role.INSTITUTE_HEAD, institute=cls.w.x)

        def fill(institute, word, number):
            with tenant_scope(institute):
                year = school_year("2026-27")
                student = make_student(admission_number=number, full_name=f"{word} Student", class_name="BA Year 1")
                father = Guardian.objects.create(full_name=f"{word} Father", phone="9000000001")
                StudentGuardian.objects.create(student=student, guardian=father, relation="father")
                staff = StaffMember.objects.create(staff_number=f"{word[:2]}-1", full_name=f"{word} Staff",
                                                   joining_date=datetime.date(2026, 1, 1))
                leave_year = LeaveYear.objects.create(start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2026, 12, 31),
                                                      is_current=True)
                Leave.objects.create(staff=staff, leave_type=LeaveType.objects.create(code="CL", name="Casual leave"),
                                     leave_year=leave_year, start=datetime.date(2026, 11, 2), end=datetime.date(2026, 11, 2),
                                     days=1)
                Holiday.objects.create(day=datetime.date(2026, 8, 15), name=f"{word} Holiday")
                DocumentType.objects.create(name=f"{word} Paper", code=f"{word[:3].upper()}P", category="admission",
                                            is_required=True)
                scheme = Scheme.objects.create(name=f"{word} Scheme", code=f"{word[:3].upper()}S")
                application = Application.objects.create(student=student, scheme=scheme, academic_year=year)
                exam = make_exam(f"{word} Exam", datetime.date(2026, 10, 1))
                ExamCondition.objects.create(application=application, exam=exam, status=ConditionStatus.REPAYMENT_DUE,
                                             amount_due=Decimal("5000"))

        fill(cls.w.a, "Ourinst", "A-1")
        fill(cls.w.b, "Otherinst", "B-1")

    def check(self, user, url, own, **params):
        response = self.live(user, url, **params)
        self.assertResultsOnly(response)
        if own:
            self.assertContains(response, own)
        self.assertNotContains(response, "Otherinst")
        return response

    def test_staff_list(self):
        url = reverse("staff:list")
        self.check(self.w.hr_a, url, "Ourinst Staff", q="inst")
        self.assertRefused(self.cashier, url, q="inst")

    def test_monthly_attendance_sheet(self):
        url = reverse("staff:attendance_month")
        response = self.check(self.w.hr_a, url, "Ourinst Staff", month="2026-10")
        self.assertContains(response, 'data-keep-scroll')  # the sheet keeps its sideways scroll position
        self.assertContains(response, "<title>Monthly attendance sheet: October 2026 · Institute Platform</title>")
        self.assertRefused(self.cashier, url, month="2026-10")

    def test_leave_list(self):
        url = reverse("staff:leave_list")
        self.check(self.w.hr_a, url, "Ourinst Staff", q="inst", status="waiting")
        self.check(self.w.head_a, url, "Ourinst Staff", status="all")
        self.assertRefused(self.cashier, url, q="inst")
        self.assertRefused(self.registrar, url, status="all")

    def test_holidays(self):
        url = reverse("staff:holidays")
        response = self.check(self.w.hr_a, url, "Ourinst Holiday", year="2026")
        self.assertContains(response, 'id="holiday-form-year" value="2026" hx-swap-oob="true"')
        self.assertRefused(self.cashier, url, year="2026")

    def test_missing_documents(self):
        url = reverse("documents:missing")
        self.check(self.registrar, url, "Ourinst Student")
        self.assertRefused(self.w.hr_a, url)

    def test_scholarship_list(self):
        url = reverse("scholarships:list")
        self.check(self.w.head_a, url, "Ourinst Student", q="inst")
        self.assertRefused(self.registrar, url, q="inst")

    def test_must_pay_back(self):
        url = reverse("scholarships:pay_back")
        response = self.check(self.w.head_a, url, "Ourinst Student", show="")
        self.assertContains(response, 'id="list-heading" hx-swap-oob="innerHTML"')
        self.assertRefused(self.registrar, url, show="repaid")

    def test_who_can_use_the_portal(self):
        url = reverse("core:access_list")
        response = self.live(self.w.chairman, url, role=Role.INSTITUTE_HEAD)
        self.assertResultsOnly(response)
        self.assertContains(response, "head.a@example.test")
        self.assertNotContains(response, "head.x@example.test")  # another group
        self.assertRefused(self.w.hr_a, url, role=Role.INSTITUTE_HEAD)

    def test_student_dashboard(self):
        url = reverse("dashboards:students")
        self.check(self.registrar, url, None)
        self.assertRefused(self.w.hr_a, url)

    def test_scholarship_dashboard(self):
        url = reverse("dashboards:scholarships")
        self.check(self.w.head_a, url, None)
        self.assertRefused(self.registrar, url)

    def test_scholarship_student_picker_only_suggests(self):
        url = reverse("scholarships:create")
        response = self.check(self.w.head_a, url, "Ourinst Student", q="inst")
        self.assertContains(response, "Ourinst Father")
        self.assertContains(response, 'data-value="A-1"')
        self.assertNotContains(response, "data-href")  # picking only fills in the number
        exact = self.live(self.w.head_a, url, q="A-1")
        self.assertEqual(exact.status_code, 200)  # an exact number is still only a suggestion
        page = self.client.get(url)
        self.assertContains(page, 'data-suggest-pick="fill"')
        self.assertRefused(self.registrar, url, q="inst")

    def test_collect_fees_suggestions_only_suggest(self):
        url = reverse("finance:collect_search")
        response = self.check(self.cashier, url, "Ourinst Student", q="inst")
        for text in ("A-1", "Ourinst Student", "BA Year 1", "Ourinst Father"):
            self.assertContains(response, text)  # admission number, name, class and father's name
        self.assertNotContains(response, "autofocus")
        # An exact admission number typed into the box is still only suggested: never opened by itself.
        exact = self.live(self.cashier, url, q="A-1")
        self.assertEqual(exact.status_code, 200)
        self.assertContains(exact, 'role="option"')
        self.assertNotContains(self.live(self.cashier, url, q="B-1"), "Otherinst")
        self.assertRefused(self.w.hr_a, url, q="inst")

    def test_collect_fees_exact_number_and_enter_still_goes_straight_to_the_student(self):
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("finance:collect_search"), {"q": "a-1"})
        with tenant_scope(self.w.a):
            from apps.students.models import Student
            pk = Student.objects.get(admission_number="A-1").pk
        self.assertRedirects(response, reverse("finance:collect", args=[pk]), fetch_redirect_response=False)
        # Another institute's number is not found.
        other = self.client.get(reverse("finance:collect_search"), {"q": "B-1"})
        self.assertEqual(other.status_code, 200)
        self.assertNotContains(other, "Otherinst")

    def test_full_pages_have_the_live_parts(self):
        self.client.force_login(self.w.head_a)
        for name in ("staff:list", "scholarships:list", "scholarships:pay_back", "documents:missing",
                     "staff:attendance_month", "staff:holidays", "fees:concessions", "dashboards:students"):
            page = self.client.get(reverse(name))
            self.assertContains(page, 'id="live-filters" data-live', msg_prefix=name)
            self.assertContains(page, 'role="status" aria-live="polite"', msg_prefix=name)
            self.assertContains(page, "Searching…", msg_prefix=name)

    def test_staff_monthly_tab_has_no_button_to_press(self):
        from apps.staff.models import StaffMember

        with tenant_scope(self.w.a):
            staff = StaffMember.objects.get(full_name="Ourinst Staff")
        self.client.force_login(self.w.hr_a)
        page = self.client.get(reverse("staff:detail", args=[staff.pk]), {"tab": "attendance"}).content.decode()
        self.assertIn('<select name="month" data-auto-submit>', page)
        shows = re.findall(r'(<noscript>)?<button type="submit" class="button-small">Show</button>', page)
        self.assertTrue(shows and all(shows))

    def test_search_buttons_stay_and_filter_only_pages_work_without_javascript(self):
        self.client.force_login(self.w.head_a)
        for name in ("staff:list", "scholarships:list"):
            self.assertContains(self.client.get(reverse(name)), '<button type="submit" class="button">Search</button>')
        page = self.client.get(reverse("documents:missing"))
        self.assertContains(page, '<noscript><button type="submit" class="button-small">Show</button></noscript>')


class LiveMoneyListsTests(CollectBase, LiveCase):
    """Money lists: viewing only, never another institute's money, never another cashier's collections."""

    def setUp(self):
        super().setUp()
        self.collect(self.cashier, self.asha, amount="12000")
        self.head_b = make_user("head.b@example.test")
        grant(self.head_b, Role.INSTITUTE_HEAD, institute=self.w.b)
        with tenant_scope(self.w.b):
            school_year("2026-27")
        self.other_cashier = make_user("cashier2.a@example.test")
        grant(self.other_cashier, Role.CASHIER, institute=self.w.a)

    def test_collections(self):
        url = reverse("finance:collections")
        own = self.live(self.w.head_a, url, day="10-08-2026")
        self.assertResultsOnly(own)
        self.assertContains(own, "A/2026-27/00001")
        self.assertContains(own, 'id="list-heading" hx-swap-oob="innerHTML">Collections of 10-08-2026')
        self.assertNotContains(self.live(self.head_b, url, day="10-08-2026"), "A/2026-27/00001")
        self.assertNotContains(self.live(self.other_cashier, url, day="10-08-2026"), "A/2026-27/00001")
        self.assertRefused(self.w.hr_a, url, day="10-08-2026")

    def test_fees_agreed_at_admission(self):
        from apps.fees.models import FeeAgreement

        with tenant_scope(self.w.a):
            FeeAgreement.objects.create(student=self.asha, year=self.year, reason_kind="sibling", reason="Fake sibling",
                                        total_standard=Decimal("20000"), total_agreed=Decimal("18000"), less=Decimal("2000"),
                                        more=Decimal("0"), limit=Decimal("0"), needs_approval=True, agreed_by=self.w.head_a)
        url = reverse("fees:agreed_list")
        own = self.live(self.w.head_a, url, year=str(self.year.pk), q="asha")
        self.assertResultsOnly(own)
        self.assertContains(own, "Fake sibling")
        self.assertNotContains(self.live(self.head_b, url, q="asha"), "Fake sibling")
        self.assertRefused(self.cashier, url, q="asha")
        self.assertRefused(self.w.hr_a, url, q="asha")

    def test_todays_money(self):
        url = reverse("finance:today")
        own = self.live(self.w.head_a, url, day="10-08-2026")
        self.assertResultsOnly(own)
        self.assertContains(own, "₹12,000.00")
        self.assertNotContains(self.live(self.head_b, url, day="10-08-2026"), "₹12,000.00")
        self.assertRefused(self.cashier, url, day="10-08-2026")

    def test_fees_due(self):
        url = reverse("fees:due")
        own = self.live(self.w.head_a, url, by="20-01-2027")  # after the second instalment: Asha owes 8,000
        self.assertResultsOnly(own)
        self.assertContains(own, "Asha Fakename")
        self.assertContains(own, 'hx-swap-oob="innerHTML">Fees due by 20-01-2027')
        # The browser tab title follows too (HTMX takes it from the <title> of the answer), same text as the full page.
        self.assertContains(own, "<title>Fees due by 20-01-2027 · Institute Platform</title>")
        full = self.client.get(url, {"by": "20-01-2027"})
        self.assertContains(full, "<title>Fees due by 20-01-2027 · Institute Platform</title>")
        self.assertNotContains(self.live(self.head_b, url, by="20-01-2027"), "Asha Fakename")
        self.assertRefused(self.cashier, url, by="20-01-2027")

    def test_concessions(self):
        from apps.fees.models import Concession

        with tenant_scope(self.w.a):
            Concession.objects.create(student=self.asha, year=self.year, kind="other", amount=Decimal("1000"),
                                      reason="Ourinst reason", asked_by=self.w.head_a)
        url = reverse("fees:concessions")
        own = self.live(self.w.head_a, url, year=self.year.pk)
        self.assertResultsOnly(own)
        self.assertContains(own, "Asha Fakename")
        self.assertNotContains(self.live(self.head_b, url), "Asha Fakename")
        self.assertRefused(self.cashier, url)

    def test_money_dashboard(self):
        url = reverse("dashboards:money")
        own = self.live(self.w.head_a, url, period="today")
        self.assertResultsOnly(own)
        self.assertContains(own, "12,000")
        self.assertNotContains(self.live(self.head_b, url, period="today"), "12,000")
        self.assertRefused(self.cashier, url, period="today")
        self.client.force_login(self.w.head_a)
        page = self.client.get(url)
        self.assertContains(page, 'data-live-wait="600"')  # several quick changes run the figures once

    def test_money_screens_only_show(self):
        """A live refresh never changes a money record: these lists answer GET only."""
        from apps.finance.models import Payment, Receipt

        self.client.force_login(self.w.head_a)
        with tenant_scope(self.w.a):
            before = (Payment.objects.count(), Receipt.objects.count())
        for name in ("finance:collections", "finance:today"):
            self.assertEqual(self.client.post(reverse(name), {"day": "10-08-2026"}, **LIVE).status_code, 405)
            self.client.get(reverse(name), {"day": "10-08-2026"}, **LIVE)
        with tenant_scope(self.w.a):
            self.assertEqual((Payment.objects.count(), Receipt.objects.count()), before)

    def test_date_boxes_refresh_only_when_complete(self):
        self.client.force_login(self.w.head_a)
        for name in ("fees:due", "finance:collections", "finance:today"):
            page = self.client.get(reverse(name))
            self.assertContains(page, 'data-live-value="date"', msg_prefix=name)
        # The script checks the whole date (day, month and four-digit year) before sending.
        from django.contrib.staticfiles import finders
        script = open(finders.find("js/live.js"), encoding="utf-8").read()
        self.assertIn('(\\d{4})$/', script)
        self.assertIn('redirect: "error"', script)  # a suggestion request never follows a redirect

    def test_single_dropdown_pages_have_no_button_to_press(self):
        with tenant_scope(self.w.a):
            school_year("2027-28")  # a new current year: the Fees tab now offers a choice of two years
        self.client.force_login(self.w.head_a)
        pages = [reverse("fees:setup"), reverse("students:detail", args=[self.asha.pk]) + "?tab=fees"]
        for url in pages:
            page = self.client.get(url).content.decode()
            self.assertIn("data-auto-submit", page, url)
            shows = re.findall(r'(<noscript>)?<button type="submit" class="button-small">Show</button>', page)
            self.assertTrue(shows and all(shows), url)  # every "Show" button is only for pages without JavaScript
