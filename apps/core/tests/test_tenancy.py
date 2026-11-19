from django.test import TestCase

from apps.core.tenancy import NoTenantSelected, TenantViolation, tenant_scope
from apps.core.tests.testapp.models import Note

from .helpers import make_group, make_institute


class TenantModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        group = make_group()
        cls.a = make_institute(group, "A")
        cls.b = make_institute(group, "B")
        with tenant_scope(cls.a):
            cls.note_a = Note.objects.create(title="note in A")
        with tenant_scope(cls.b):
            cls.note_b = Note.objects.create(title="note in B")

    def test_query_without_institute_fails_closed(self):
        with self.assertRaises(NoTenantSelected):
            list(Note.objects.all())
        with self.assertRaises(NoTenantSelected):
            Note.objects.count()

    def test_only_current_institute_rows_are_visible(self):
        with tenant_scope(self.a):
            self.assertEqual(list(Note.objects.values_list("title", flat=True)), ["note in A"])
            with self.assertRaises(Note.DoesNotExist):
                Note.objects.get(pk=self.note_b.pk)
        with tenant_scope(self.b):
            self.assertEqual(list(Note.objects.values_list("title", flat=True)), ["note in B"])

    def test_create_fills_institute_and_group_from_scope(self):
        with tenant_scope(self.a):
            note = Note.objects.create(title="new")
        self.assertEqual(note.institute_id, self.a.pk)
        self.assertEqual(note.group_id, self.a.group_id)

    def test_cannot_save_into_another_institute(self):
        with tenant_scope(self.a), self.assertRaises(TenantViolation):
            Note.objects.create(title="sneaky", institute=self.b)

    def test_cannot_save_without_institute_selected(self):
        with self.assertRaises(NoTenantSelected):
            Note(title="orphan", institute=self.a).save()

    def test_unscoped_manager_sees_everything_deliberately(self):
        self.assertEqual(Note.unscoped.count(), 2)
