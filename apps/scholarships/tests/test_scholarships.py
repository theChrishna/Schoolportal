import datetime
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user, make_exam, make_student, school_year
from apps.scholarships import services
from apps.scholarships.models import Application, Payment, Scheme, StatusEntry
from apps.scholarships.status import ApplicationStatus
from apps.students.models import Student


class ScholarshipBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            cls.student = make_student(admission_number="A-1", full_name="Asha Fakename", class_name="BA Year 1")
            cls.scheme = Scheme.objects.create(name="Fake Post-matric", code="POSTMATRIC")
            request = RequestFactory().post("/")
            request.user = cls.w.head_a
            cls.application = services.create_application(request=request, student=cls.student, scheme=cls.scheme,
                                                          academic_year=school_year())

    def as_user(self, user, institute=None):
        self.client.force_login(user)
        if institute:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})

    def reload(self):
        with tenant_scope(self.w.a):
            return Application.objects.get(pk=self.application.pk)

    def move(self, to_status, **data):
        return self.client.post(reverse("scholarships:status", args=[self.application.pk, to_status]), data)

    def approve_and_pay(self, amount="12000"):
        self.as_user(self.w.head_a)
        self.move("under_review")
        self.move("approved")
        self.as_user(self.w.accountant_both, self.w.a)
        data = {"amount": amount, "paid_on": "05-08-2026", "reference": "FAKE-TXN-1", "route": "unknown"}
        self.client.post(reverse("scholarships:payment", args=[self.application.pk]), {**data, "step": "check"})
        return self.client.post(reverse("scholarships:payment", args=[self.application.pk]), {**data, "step": "save"})


class StatusRuleTests(ScholarshipBase):
    def test_moves_forward_and_keeps_history(self):
        self.as_user(self.w.head_a)
        self.move("under_review")
        self.move("approved", amount_sanctioned="12000")
        app = self.reload()
        self.assertEqual(app.status, ApplicationStatus.APPROVED)
        self.assertEqual(app.amount_sanctioned, Decimal("12000.00"))
        with tenant_scope(self.w.a):
            self.assertEqual(list(StatusEntry.objects.filter(application=app).order_by("id").values_list("to_status", flat=True)),
                             ["applied", "under_review", "approved"])

    def test_cannot_go_backward_or_skip(self):
        self.as_user(self.w.head_a)
        self.move("approved")  # skipping "Being checked" is not allowed
        self.assertEqual(self.reload().status, ApplicationStatus.APPLIED)

    def test_not_approved_needs_a_reason(self):
        self.as_user(self.w.head_a)
        response = self.move("rejected", reason="")
        self.assertContains(response, "Please fill this in.")
        self.assertEqual(self.reload().status, ApplicationStatus.APPLIED)

    def test_correction_goes_back_one_step_with_a_reason(self):
        self.as_user(self.w.head_a)
        self.move("under_review")
        self.client.post(reverse("scholarships:correct", args=[self.application.pk]), {"reason": "Clicked by mistake"})
        self.assertEqual(self.reload().status, ApplicationStatus.APPLIED)
        with tenant_scope(self.w.a):
            self.assertTrue(StatusEntry.objects.filter(application=self.application, is_correction=True).exists())

    def test_accountant_cannot_change_status(self):
        self.as_user(self.w.accountant_both, self.w.a)
        self.assertEqual(self.move("under_review").status_code, 403)


class PaymentTests(ScholarshipBase):
    def test_check_step_saves_nothing_then_payment_marks_money_paid(self):
        self.as_user(self.w.head_a)
        self.move("under_review")
        self.move("approved")
        self.as_user(self.w.accountant_both, self.w.a)
        data = {"amount": "12000.50", "paid_on": "05-08-2026", "reference": "FAKE-1", "route": "direct_to_student"}
        check = self.client.post(reverse("scholarships:payment", args=[self.application.pk]), {**data, "step": "check"})
        self.assertContains(check, "₹12,000.50")
        self.assertContains(check, "The status will change to “Money paid”.")
        with tenant_scope(self.w.a):
            self.assertFalse(Payment.objects.exists())
        self.client.post(reverse("scholarships:payment", args=[self.application.pk]), {**data, "step": "save"})
        app = self.reload()
        self.assertEqual(app.status, ApplicationStatus.PAID)
        with tenant_scope(self.w.a):
            self.assertEqual(app.net_paid, Decimal("12000.50"))
        self.assertTrue(AuditEvent.objects.filter(action="scholarship_payment_recorded").exists())

    def test_reversal_by_head_goes_back_to_approved_and_keeps_the_record(self):
        self.approve_and_pay()
        with tenant_scope(self.w.a):
            payment = Payment.objects.get()
        url = reverse("scholarships:payment_reverse", args=[self.application.pk, payment.pk])
        self.assertEqual(self.client.post(url, {"reason": "x", "step": "save"}).status_code, 403)  # accountant
        self.as_user(self.w.head_a)
        self.client.post(url, {"reason": "Entered for the wrong student", "step": "save"})
        app = self.reload()
        self.assertEqual(app.status, ApplicationStatus.APPROVED)
        with tenant_scope(self.w.a):
            self.assertEqual(Payment.objects.count(), 2)
            self.assertEqual(app.net_paid, Decimal("0"))

    def test_payment_records_cannot_be_changed_or_have_zero_amount(self):
        self.approve_and_pay()
        with tenant_scope(self.w.a):
            payment = Payment.objects.get()
            with self.assertRaises(PermissionError):
                payment.save()
            with self.assertRaises(PermissionError):
                payment.delete()
            with self.assertRaises(IntegrityError), transaction.atomic():
                Payment.objects.create(application=self.application, amount=Decimal("0"), paid_on=datetime.date(2026, 8, 5))


class AccessAndRulesTests(ScholarshipBase):
    def test_registrar_and_hr_cannot_see_scholarships(self):
        for user in (self.registrar, self.w.hr_a):
            self.as_user(user)
            self.assertEqual(self.client.get(reverse("scholarships:list")).status_code, 403)
        self.as_user(self.registrar)
        profile = self.client.get(reverse("students:detail", args=[self.student.pk]))
        self.assertNotContains(profile, "?tab=scholarship")

    def test_other_institute_cannot_see_the_application(self):
        self.as_user(self.w.accountant_both, self.w.b)
        self.assertEqual(self.client.get(reverse("scholarships:detail", args=[self.application.pk])).status_code, 404)

    def test_missing_undertaking_warns_and_the_switch_blocks(self):
        self.as_user(self.w.head_a)
        self.move("under_review")
        self.assertContains(self.client.get(reverse("scholarships:status", args=[self.application.pk, "approved"])),
                            "The signed undertaking is missing.")
        with tenant_scope(self.w.a):
            Scheme.objects.filter(pk=self.scheme.pk).update(undertaking_blocks_approval=True)
        response = self.move("approved")
        self.assertContains(response, "needs a signed undertaking that has been checked")
        self.assertEqual(self.reload().status, ApplicationStatus.UNDER_REVIEW)

    def test_student_with_active_scholarship_cannot_be_marked_added_by_mistake(self):
        self.as_user(self.w.head_a)
        response = self.client.post(reverse("students:status", args=[self.student.pk]), {
            "to_status": "entered_in_error", "effective_date": "01-11-2026", "reason": "Duplicate"})
        self.assertContains(response, "Cancel the scholarship first")
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.get(pk=self.student.pk).status, "active")
