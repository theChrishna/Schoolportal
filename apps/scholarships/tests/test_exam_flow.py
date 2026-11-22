import datetime
import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.core.models import AuditEvent
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_user
from apps.documents.fake import fake_pdf
from apps.exams.models import Exam, ExamAttendance
from apps.scholarships import conditions as cond
from apps.scholarships import services
from apps.scholarships.models import Application, ExamCondition, Scheme
from apps.scholarships.status import ConditionStatus
from apps.students.models import Student


class ExamFlowBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            cls.s1 = Student.objects.create(admission_number="A-1", full_name="Asha Fakename", class_name="BA Year 1")
            cls.s2 = Student.objects.create(admission_number="A-2", full_name="Bina Fakename", class_name="BA Year 1")
            cls.s3 = Student.objects.create(admission_number="A-3", full_name="Chitra Fakename", class_name="BA Year 1")
            cls.scheme = Scheme.objects.create(name="Fake Post-matric", code="POSTMATRIC")
            request = RequestFactory().post("/")
            request.user = cls.w.head_a
            cls.apps = []
            for student in (cls.s1, cls.s2):
                app = services.create_application(request=request, student=student, scheme=cls.scheme, academic_year="2026-27")
                services.change_status(request=request, application=app, to_status="under_review")
                services.change_status(request=request, application=app, to_status="approved")
                services.record_payment(request=request, application=app, amount=Decimal("12000"),
                                        paid_on=datetime.date(2026, 9, 15), reference="FAKE")
                cls.apps.append(app)
            cls.exam = Exam.objects.create(name="Fake BA Part I", academic_year="2026-27",
                                           start_date=datetime.date(2027, 3, 10), class_names=["BA Year 1"])
            cls.old_exam = Exam.objects.create(name="Fake earlier exam", academic_year="2026-27",
                                               start_date=datetime.date(2026, 9, 1), class_names=["BA Year 1"])

    def login(self, user, institute=None):
        self.client.force_login(user)
        if institute:
            self.client.post(reverse("core:select_institute"), {"institute": institute.pk})

    def follow_up(self):
        self.login(self.w.head_a)
        self.client.post(reverse("scholarships:track_exam", args=[self.exam.pk]))

    def enter(self, absent, step):
        return self.client.post(reverse("exams:attendance", args=[self.exam.pk]),
                                {"class_names": ["BA Year 1"], "absent_numbers": absent, "sheet": "", "step": step})

    def condition(self, student):
        with tenant_scope(self.w.a):
            return ExamCondition.objects.get(application__student=student, exam=self.exam)


class FollowUpAndAttendanceTests(ExamFlowBase):
    def test_only_exams_on_or_after_the_payment_date_are_followed_up(self):
        self.follow_up()
        with tenant_scope(self.w.a):
            self.assertEqual(ExamCondition.objects.filter(exam=self.exam).count(), 2)
            track, older = cond.candidates(self.old_exam)
            self.assertEqual((len(track), len(older)), (0, 2))

    def test_head_adds_an_older_exam_by_hand_with_a_reason(self):
        self.login(self.w.head_a)
        url = reverse("scholarships:exam_by_hand", args=[self.apps[0].pk])
        self.assertContains(self.client.post(url, {"exam": self.old_exam.pk, "reason": ""}), "Please fill this in.")
        self.client.post(url, {"exam": self.old_exam.pk, "reason": "Scheme rule applies to the earlier exam"})
        with tenant_scope(self.w.a):
            self.assertTrue(ExamCondition.objects.get(exam=self.old_exam).added_by_hand)

    def test_attendance_is_checked_first_then_everyone_else_appeared(self):
        self.follow_up()
        self.login(self.registrar)
        check = self.enter("A-1", "check")
        self.assertContains(check, "Asha Fakename")
        self.assertContains(check, "1 absent")
        with tenant_scope(self.w.a):
            self.assertFalse(ExamAttendance.objects.exists())  # nothing saved before confirming
        self.enter("A-1", "save")
        with tenant_scope(self.w.a):
            marks = dict(ExamAttendance.objects.values_list("student__admission_number", "status"))
        self.assertEqual(marks, {"A-1": "absent", "A-2": "appeared", "A-3": "appeared"})
        self.assertEqual(self.condition(self.s1).status, ConditionStatus.ABSENT)
        self.assertEqual(self.condition(self.s2).status, ConditionStatus.APPEARED)

    def test_unknown_number_blocks_saving(self):
        self.login(self.registrar)
        response = self.enter("A-1, NOPE-9", "save")
        self.assertContains(response, "No student has the admission number NOPE-9")
        with tenant_scope(self.w.a):
            self.assertFalse(ExamAttendance.objects.exists())

    def test_sheet_scan_is_private_and_logged(self):
        self.login(self.registrar)
        self.client.post(reverse("exams:sheet_upload", args=[self.exam.pk]),
                         {"title": "Hall 2", "file": SimpleUploadedFile("sheet.pdf", fake_pdf("sheet"))})
        with tenant_scope(self.w.a):
            sheet = self.exam.sheets.get()
        opened = self.client.get(reverse("exams:sheet_open", args=[self.exam.pk, sheet.pk]))
        self.assertIn("expires=60", opened["Location"])
        self.assertTrue(AuditEvent.objects.filter(action="attendance_sheet_opened").exists())
        self.login(self.w.accountant_both, self.w.a)
        self.assertEqual(self.client.get(reverse("exams:sheet_open", args=[self.exam.pk, sheet.pk])).status_code, 403)

    def test_blank_sheet_lists_the_class(self):
        self.login(self.registrar)
        page = self.client.get(reverse("exams:blank_sheet", args=[self.exam.pk]), {"class": "BA Year 1"})
        self.assertContains(page, "Chitra Fakename")


class PayBackTests(ExamFlowBase):
    def setUp(self):
        self.follow_up()
        self.login(self.registrar)
        self.enter("A-1", "save")

    def confirm_due(self, user, institute=None, amount="12000", reason=""):
        self.login(user, institute)
        return self.client.post(reverse("scholarships:confirm_due", args=[self.condition(self.s1).pk]),
                                {"amount": amount, "reason": reason, "step": "save"})

    def pay(self, amount, reference="RCPT-1"):
        return self.client.post(reverse("scholarships:repayment", args=[self.condition(self.s1).pk]),
                                {"amount": amount, "paid_on": "01-05-2027", "reference": reference, "step": "save"})

    def test_absent_list_and_confirming_must_pay_back(self):
        self.login(self.w.head_a)
        absent = self.client.get(reverse("scholarships:absent"))
        self.assertContains(absent, "Asha Fakename")
        self.assertNotContains(absent, "Excused")  # switched off for every scheme
        self.assertEqual(self.confirm_due(self.w.accountant_both, self.w.a).status_code, 403)
        self.confirm_due(self.w.head_a)
        c = self.condition(self.s1)
        self.assertEqual((c.status, c.amount_due), (ConditionStatus.REPAYMENT_DUE, Decimal("12000.00")))

    def test_different_amount_needs_a_reason(self):
        response = self.confirm_due(self.w.head_a, amount="6000")
        self.assertContains(response, "Please write why.")
        self.assertEqual(self.condition(self.s1).status, ConditionStatus.ABSENT)

    def test_paying_back_in_parts_needs_reference_and_ends_as_paid_back(self):
        self.confirm_due(self.w.head_a)
        self.login(self.w.accountant_both, self.w.a)
        self.assertContains(self.pay("5000", reference=""), "Write the receipt or reference number, or choose a proof document.")
        self.pay("5000")
        c = self.condition(self.s1)
        with tenant_scope(self.w.a):
            self.assertEqual((c.status, c.balance), (ConditionStatus.REPAYMENT_DUE, Decimal("7000.00")))
        self.assertContains(self.pay("8000"), "more than is still to be paid back")
        self.pay("7000", reference="RCPT-2")
        self.assertEqual(self.condition(self.s1).status, ConditionStatus.REPAID)

    def test_correcting_a_paying_back_record_reopens_it(self):
        self.confirm_due(self.w.head_a)
        self.login(self.w.accountant_both, self.w.a)
        self.pay("12000")
        with tenant_scope(self.w.a):
            record = self.condition(self.s1).repayments.get()
        self.login(self.w.head_a)
        self.client.post(reverse("scholarships:repayment_reverse", args=[self.condition(self.s1).pk, record.pk]),
                         {"reason": "Receipt belonged to another student", "step": "save"})
        self.assertEqual(self.condition(self.s1).status, ConditionStatus.REPAYMENT_DUE)

    def test_mark_cannot_change_once_past_absent(self):
        self.confirm_due(self.w.head_a)
        self.login(self.registrar)
        with tenant_scope(self.w.a):
            mark = ExamAttendance.objects.get(student=self.s1)
        response = self.client.post(reverse("exams:correct", args=[self.exam.pk, mark.pk]),
                                    {"to_status": "appeared", "reason": "Typed the wrong number"})
        self.assertContains(response, "already at “Must pay back”")

    def test_student_who_left_still_owes(self):
        self.confirm_due(self.w.head_a)
        self.client.post(reverse("students:status", args=[self.s1.pk]),
                         {"to_status": "left", "effective_date": "01-04-2027", "reason": "Took transfer certificate"})
        with tenant_scope(self.w.a):
            self.assertEqual(Student.objects.get(pk=self.s1.pk).status, "left")
        self.assertContains(self.client.get(reverse("scholarships:pay_back")), "Asha Fakename")


class ListUploadPrintTests(ExamFlowBase):
    HEADER = "admission_number,scheme_code,academic_year,status,payment_amount,payment_date\n"

    def upload(self, body):
        self.login(self.w.head_a)
        self.client.post(reverse("scholarships:import"),
                         {"file": SimpleUploadedFile("list.csv", (self.HEADER + body).encode(), content_type="text/csv")})
        from apps.scholarships.models import ScholarshipImport

        with tenant_scope(self.w.a):
            return ScholarshipImport.objects.order_by("-id").first()

    def test_list_upload_adds_and_only_moves_forward(self):
        bad = self.upload("A-1,POSTMATRIC,2026-27,approved,,\n")  # A-1 is already "Money paid"
        self.assertEqual(bad.error_count, 1)
        batch = self.upload("A-3,POSTMATRIC,2026-27,money paid,9000,20-09-2026\n")
        self.assertEqual(batch.error_count, 0)
        self.client.post(reverse("scholarships:import_confirm", args=[batch.pk]))
        with tenant_scope(self.w.a):
            app = Application.objects.get(student=self.s3)
            self.assertEqual((app.status, app.net_paid), ("paid", Decimal("9000.00")))

    def test_registrar_cannot_upload_the_list(self):
        self.login(self.registrar)
        self.assertEqual(self.client.get(reverse("scholarships:import")).status_code, 403)

    def test_print_view_and_safe_excel(self):
        with tenant_scope(self.w.a):
            Student.objects.filter(pk=self.s2.pk).update(full_name="=HYPERLINK(\"x\")")
        self.login(self.w.head_a)
        printed = self.client.get(reverse("scholarships:list"), {"print": "1"})
        self.assertContains(printed, "Print this page")
        export = self.client.get(reverse("scholarships:list"), {"export": "xlsx"})
        ws = load_workbook(io.BytesIO(export.content)).active
        names = [ws.cell(row=r, column=2).value for r in range(2, ws.max_row + 1)]
        self.assertIn("'=HYPERLINK(\"x\")", names)
