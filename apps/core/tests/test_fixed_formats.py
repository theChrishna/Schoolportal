"""
Fixed-format boxes (static/js/inputs.js): dates and phone numbers are typed as digits and the script adds the hyphens.
The formatting rules are tested in apps/core/tests/inputs.test.js (run with Node, see docs/ui-guidelines.md).
Here: the boxes carry the markers, the script is loaded, and the server still checks every value in plain words.
"""

import datetime

from django import forms
from django.test import TestCase
from django.urls import reverse

from apps.core.fields import DateDMYField, PhoneInput
from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import make_student, World, grant, make_user, school_class, school_year
from apps.students.forms import GuardianForm, NewStudentForm, StudentForm
from apps.students.services import normalize_phone


class DateBox(forms.Form):
    day = DateDMYField()


class WidgetTests(TestCase):
    def test_date_and_phone_boxes_carry_the_markers(self):
        html = str(DateBox()["day"])
        self.assertIn('data-format="date"', html)
        self.assertIn('maxlength="10"', html)
        self.assertIn('inputmode="numeric"', html)
        phone = PhoneInput().render("phone", "")
        self.assertIn('data-format="phone"', phone)
        self.assertIn('type="tel"', phone)

    def test_every_date_and_phone_box_of_the_student_forms_is_marked(self):
        w = World()
        with tenant_scope(w.a):
            school_year()
            school_class("BA Year 1")
            marks = {}
            for form in (StudentForm(), NewStudentForm(), GuardianForm()):
                for name, field in form.fields.items():
                    if field.widget.attrs.get("data-format"):
                        marks.setdefault(type(form).__name__, {})[name] = field.widget.attrs["data-format"]
        self.assertEqual(marks["StudentForm"], {"date_of_birth": "date", "admission_date": "date", "phone": "phone"})
        self.assertEqual(marks["NewStudentForm"]["guardian_phone"], "phone")
        self.assertEqual(marks["GuardianForm"], {"phone": "phone", "alt_phone": "phone"})
        # Admission numbers are left alone: they follow the institute's own format.
        self.assertNotIn("admission_number", marks["StudentForm"])


class ServerStillChecksTests(TestCase):
    def test_a_date_can_be_typed_with_or_without_hyphens(self):
        field = DateDMYField()
        for text in ("05-08-2007", "05082007", "5-8-2007", "05/08/2007", "05.08.2007", "2007-08-05"):
            self.assertEqual(field.clean(text), datetime.date(2007, 8, 5), text)

    def test_an_impossible_or_half_typed_date_gets_the_plain_words_error(self):
        form = DateBox({"day": "31-02-2007"})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["day"], ["Write the date as DD-MM-YYYY, for example 05-08-2007."])
        for text in ("3102207", "0508", "05-08", "ab-cd-efgh"):
            self.assertFalse(DateBox({"day": text}).is_valid(), text)

    def test_phone_numbers_are_still_normalised_and_checked_on_the_server(self):
        self.assertEqual(normalize_phone("98765 43210"), "9876543210")
        self.assertEqual(normalize_phone("+91 98765-43210"), "9876543210")
        with self.assertRaises(ValueError):
            normalize_phone("98765")


class PagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.fmt@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            school_year()
            school_class("BA Year 1")

    def test_the_script_is_loaded_before_live_search_on_every_page(self):
        self.client.force_login(self.registrar)
        page = self.client.get(reverse("students:create")).content.decode()
        self.assertIn("js/inputs.js", page)
        self.assertLess(page.index("js/inputs.js"), page.index("js/live.js"))

    def test_add_student_page_marks_dates_and_phones_and_the_server_explains_a_bad_date(self):
        self.client.force_login(self.registrar)
        page = self.client.get(reverse("students:create"))
        for name, kind in (("date_of_birth", "date"), ("admission_date", "date"), ("phone", "phone"), ("guardian_phone", "phone")):
            self.assertContains(page, f'name="{name}"')
            self.assertRegex(page.content.decode(), rf'<input[^>]*name="{name}"[^>]*data-format="{kind}"|<input[^>]*data-format="{kind}"[^>]*name="{name}"')
        bad = self.client.post(reverse("students:create"), {
            "admission_number": "FMT-1", "full_name": "Fake Fmt", "date_of_birth": "31-02-2007", "phone": ""})
        self.assertContains(bad, "Write the date as DD-MM-YYYY, for example 05-08-2007.")
        with tenant_scope(self.w.a):
            from apps.students.models import Student

            self.assertFalse(Student.objects.filter(admission_number="FMT-1").exists())

    def test_hand_written_date_boxes_of_live_filters_are_marked_too(self):
        import datetime

        from apps.finance import services
        from apps.finance.models import MoneyAccount, Payment

        with tenant_scope(self.w.a):  # the money pages show their filters once money has come in
            Payment.objects.create(student=make_student(admission_number="FMT-P"), amount=100,
                                   received_on=datetime.date(2026, 8, 1), collected_by=self.w.head_a,
                                   account=services.system_account(MoneyAccount.Kind.CASH))
        self.client.force_login(self.w.head_a)
        for name, field in (("fees:due", "by"), ("finance:collections", "day"), ("finance:today", "day")):
            page = self.client.get(reverse(name)).content.decode()
            self.assertRegex(page, rf'<input[^>]*name="{field}"[^>]*data-format="date"[^>]*data-live-value="date"', name)
