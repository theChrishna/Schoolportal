"""
Full access mode: the platform admin really does the work of each module (money, students, staff, documents,
scholarships), not only opens the pages. Each test reuses a module's own FAKE setup with the admin as the actor.
"""

from decimal import Decimal

from django.test import override_settings
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.core.tests.test_full_access import mark_demo
from apps.documents.tests.test_documents import DocumentTestBase
from apps.finance.models import Receipt
from apps.finance.tests.test_collect import CollectBase
from apps.scholarships.models import Application
from apps.scholarships.status import ApplicationStatus
from apps.scholarships.tests.test_scholarships import ScholarshipBase
from apps.staff.models import StaffMember
from apps.staff.tests.test_staff import StaffBase
from apps.students.models import Student
from apps.students.tests.test_students import StudentTestBase

FULL = override_settings(PLATFORM_ADMIN_FULL_ACCESS=True, PLATFORM_ADMIN_FULL_ACCESS_GROUPS=["demo"])
D = Decimal


class AdminMixin:
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        mark_demo(cls.w.group)

    def as_admin(self):
        self.client.force_login(self.w.platform)
        self.client.post(reverse("core:select_institute"), {"institute": self.w.a.pk})

    def assert_logged_with_full_access(self, action):
        event = AuditEvent.objects.filter(action=action).latest("occurred_at")
        self.assertEqual((event.actor, event.full_access), (self.w.platform, True))


@FULL
class MoneyTests(AdminMixin, CollectBase):
    def test_sets_up_fees_collects_and_approves_a_concession(self):
        self.as_admin()
        self.collect_as_admin()
        with tenant_scope(self.w.a):
            self.assertEqual(Receipt.objects.get().payment.collected_by, self.w.platform)
        self.assert_logged_with_full_access("fee_payment_received")
        self.assertEqual(self.client.get(reverse("finance:collections")).status_code, 200)  # everyone's collections

        self.client.post(reverse("fees:concession_ask", args=[self.bina.pk]), {
            "year": self.year.pk, "reason": "Fake reason", "step": "save", "kind": "sibling",
            "head": self.tuition.pk, "percent": "50"})
        from apps.fees.models import Concession

        with tenant_scope(self.w.a):
            concession = Concession.objects.get()
        self.client.post(reverse("fees:concession_decide", args=[concession.pk]), {"decision": "approve"})
        with tenant_scope(self.w.a):
            self.assertEqual(Concession.objects.get().status, Concession.Status.APPROVED)
        self.assert_logged_with_full_access("concession_approved")

    def collect_as_admin(self):
        post = {"kind": "cash", "paid_by": "Fake Parent", "step": "save", "amount": "5000"}
        return self.client.post(reverse("finance:collect", args=[self.asha.pk]), post)


@FULL
class StudentTests(AdminMixin, StudentTestBase):
    def test_adds_a_student(self):
        self.as_admin()
        self.new_student_post()
        with tenant_scope(self.w.a):
            self.assertTrue(Student.objects.filter(admission_number="A-100").exists())
        self.assert_logged_with_full_access("student_created")


@FULL
class StaffTests(AdminMixin, StaffBase):
    def test_adds_staff(self):
        self.as_admin()
        self.add()
        with tenant_scope(self.w.a):
            self.assertTrue(StaffMember.objects.filter(staff_number="S-2").exists())
        self.assert_logged_with_full_access("staff_added")


@FULL
class DocumentTests(AdminMixin, DocumentTestBase):
    def test_uploads_and_opens_any_document(self):
        self.as_admin()
        self.upload("INCOME")  # scholarship category: no category limit in full access mode
        document = self.doc("INCOME")
        response = self.client.get(reverse("documents:open", args=[self.student.pk, document.pk]))
        self.assertEqual(response.status_code, 302)
        self.assert_logged_with_full_access("document_opened")


@FULL
class ScholarshipTests(AdminMixin, ScholarshipBase):
    def test_moves_the_status_and_records_a_payment(self):
        self.as_admin()
        self.move("under_review")
        self.move("approved")
        data = {"amount": "12000", "paid_on": "05-08-2026", "reference": "FAKE-1", "route": "unknown", "step": "save"}
        self.client.post(reverse("scholarships:payment", args=[self.application.pk]), data)
        with tenant_scope(self.w.a):
            self.assertEqual(Application.objects.get(pk=self.application.pk).status, ApplicationStatus.PAID)
        self.assert_logged_with_full_access("scholarship_payment_recorded")
