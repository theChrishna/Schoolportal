"""On paper: pages with their own letterhead do not also get the general "Printed on … by …" line."""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import reverse

from apps.fees.tests.test_student_fees import StudentFeesBase

TEMPLATES = Path(settings.BASE_DIR) / "templates"
LETTERHEAD_PAGES = ["finance/receipt.html", "finance/refund_note.html", "finance/cash_close.html",
                    "fees/statement.html", "exams/blank_sheet.html"]


class LetterheadTemplateTests(SimpleTestCase):
    def test_letterhead_pages_leave_out_the_general_line(self):
        for name in LETTERHEAD_PAGES:
            with self.subTest(template=name):
                self.assertRegex((TEMPLATES / name).read_text(), r"\{% block print_header %\}(\{#[^#]*#\})?\{% endblock %\}")

    def test_the_general_line_is_a_block_in_the_frame(self):
        base = (TEMPLATES / "base.html").read_text()
        self.assertIn('{% block print_header %}<div class="print-only print-header">', base)


class LetterheadPageTests(StudentFeesBase):
    def test_the_fee_statement_prints_only_its_own_letterhead(self):
        page = self.client.get(reverse("fees:statement", args=[self.asha.pk]) + f"?year={self.year.pk}")
        self.assertContains(page, "Fee statement")  # its own letterhead
        self.assertNotContains(page, "Printed on ")
        self.assertNotContains(page, 'class="print-only print-header"')

    def test_ordinary_printed_lists_keep_the_general_line(self):
        page = self.client.get(reverse("students:list"))
        self.assertContains(page, 'class="print-only print-header"')
        self.assertContains(page, "Printed on ")
