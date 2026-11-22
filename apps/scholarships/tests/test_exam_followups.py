import datetime

from django.urls import reverse

from apps.core.models import AuditEvent
from apps.core.tenancy import tenant_scope
from apps.exams.models import AttendanceChange, AttendanceEntry, Exam, ExamAttendance
from apps.scholarships.models import ExamCondition, StatusEntry
from apps.scholarships.status import ConditionStatus
from apps.students.models import Student

from .test_exam_flow import ExamFlowBase


class MarkAbsentByHandTests(ExamFlowBase):
    """A scholarship student who left before the exam still owes the money."""

    def setUp(self):
        with tenant_scope(self.w.a):
            # An exam that has already started (after the payment date of 15-09-2026).
            self.past_exam = Exam.objects.create(name="Fake October exam", academic_year="2026-27",
                                                 start_date=datetime.date(2026, 10, 1), class_names=["BA Year 1"])
        self.login(self.w.head_a)
        self.client.post(reverse("students:status", args=[self.s1.pk]),
                         {"to_status": "left", "effective_date": "20-09-2026", "reason": "Took transfer certificate"})
        self.client.post(reverse("scholarships:track_exam", args=[self.past_exam.pk]))
        self.login(self.registrar)
        self.client.post(reverse("exams:attendance", args=[self.past_exam.pk]),
                         {"class_names": ["BA Year 1"], "absent_numbers": "", "sheet": "", "step": "save"})

    def past_condition(self, student):
        with tenant_scope(self.w.a):
            return ExamCondition.objects.get(application__student=student, exam=self.past_exam)

    def mark(self, step, reason="Left on 20-09-2026 and did not sit the exam"):
        return self.client.post(reverse("scholarships:mark_absent", args=[self.past_condition(self.s1).pk]),
                                {"reason": reason, "step": step})

    def test_head_marks_the_left_student_absent_then_confirms_must_pay_back(self):
        self.assertEqual(self.past_condition(self.s1).status, ConditionStatus.EXAM_PENDING)  # not on the sheet
        self.login(self.w.accountant_both, self.w.a)
        self.assertEqual(self.mark("save").status_code, 403)
        self.login(self.w.head_a)
        check = self.mark("check")
        self.assertContains(check, "Left the institute")
        self.assertContains(check, "Yes, mark as absent from exam")
        self.assertEqual(self.past_condition(self.s1).status, ConditionStatus.EXAM_PENDING)  # nothing saved yet
        self.mark("save")
        condition = self.past_condition(self.s1)
        self.assertEqual(condition.status, ConditionStatus.ABSENT)
        self.assertTrue(condition.marked_absent_by_hand)
        with tenant_scope(self.w.a):
            entry = StatusEntry.objects.filter(condition=condition).first()
        self.assertIn("Marked absent by hand: Left on 20-09-2026", entry.reason)
        self.assertTrue(AuditEvent.objects.filter(action="scholarship_marked_absent_by_hand").exists())
        self.client.post(reverse("scholarships:confirm_due", args=[condition.pk]),
                         {"amount": "12000", "reason": "", "step": "save"})
        self.assertEqual(self.past_condition(self.s1).status, ConditionStatus.REPAYMENT_DUE)

    def test_refused_without_reason_or_when_the_student_has_a_mark(self):
        self.login(self.w.head_a)
        self.assertContains(self.mark("save", reason=""), "Please fill this in.")
        response = self.client.get(reverse("scholarships:mark_absent", args=[self.past_condition(self.s2).pk]))
        self.assertEqual(response.status_code, 302)  # s2 has a mark from the sheet: not possible
        self.assertEqual(self.past_condition(self.s2).status, ConditionStatus.APPEARED)

    def test_correct_a_mistake_undoes_it(self):
        self.login(self.w.head_a)
        self.mark("save")
        self.client.post(reverse("scholarships:correct_condition", args=[self.past_condition(self.s1).pk]),
                         {"reason": "He did sit the exam after all"})
        condition = self.past_condition(self.s1)
        self.assertEqual((condition.status, condition.marked_absent_by_hand), (ConditionStatus.EXAM_PENDING, False))


class AnotherSheetTests(ExamFlowBase):
    def setUp(self):
        self.follow_up()
        self.login(self.registrar)
        self.enter("A-1", "save")  # first sheet: A-1 absent, A-2 and A-3 took the exam

    def more(self, numbers, step, sheet_name="Hall 2, day 3"):
        return self.client.post(reverse("exams:more_absent", args=[self.exam.pk]), {
            "class_names": ["BA Year 1"], "absent_numbers": numbers, "sheet": "", "sheet_name": sheet_name, "step": step})

    def test_took_the_exam_becomes_absent_with_the_sheet_name_in_the_history(self):
        check = self.more("A-2", "check")
        self.assertContains(check, "Bina Fakename")
        self.assertContains(check, "Took the exam")
        self.assertContains(check, "1 more absent")
        with tenant_scope(self.w.a):
            self.assertEqual(ExamAttendance.objects.get(student=self.s2).status, "appeared")  # nothing saved yet
        self.more("A-2", "save")
        with tenant_scope(self.w.a):
            marks = dict(ExamAttendance.objects.values_list("student__admission_number", "status"))
            change = AttendanceChange.objects.get()
            entry = StatusEntry.objects.filter(condition__application__student=self.s2).first()
            self.assertEqual(AttendanceEntry.objects.filter(kind="more_absent").count(), 1)
        self.assertEqual(marks, {"A-1": "absent", "A-2": "absent", "A-3": "appeared"})  # nobody else changes
        self.assertEqual(change.reason, "From the sheet “Hall 2, day 3”")
        self.assertEqual((entry.from_status, entry.to_status), ("appeared", "absent"))
        self.assertIn("Hall 2, day 3", entry.reason)
        self.assertEqual(entry.to_status_label, "Absent from exam")

    def test_needs_a_sheet_name_and_known_numbers(self):
        self.assertContains(self.more("A-2", "save", sheet_name=""), "write a name for this sheet")
        self.assertContains(self.more("NOPE-1", "save"), "No student has the admission number NOPE-1")
        with tenant_scope(self.w.a):
            self.assertEqual(ExamAttendance.objects.get(student=self.s2).status, "appeared")
