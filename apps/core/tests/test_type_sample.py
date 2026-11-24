"""The development-only type sample page (apps/core/views_dev.py): never in production."""

from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import NoReverseMatch, reverse

from apps.core.tests.helpers import World
from apps.core.views_dev import TypeSampleView


class TypeSampleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()

    def view(self, debug):
        request = RequestFactory().get("/dev/type-sample/")
        request.user = self.w.head_a
        with override_settings(DEBUG=debug):
            return TypeSampleView.as_view()(request)

    def test_it_is_not_registered_without_debug(self):
        # Tests run with DEBUG off, as production does: the address does not exist at all.
        with self.assertRaises(NoReverseMatch):
            reverse("dev_type_sample")
        self.client.force_login(self.w.head_a)
        self.assertEqual(self.client.get("/dev/type-sample/").status_code, 404)

    def test_the_view_itself_refuses_without_debug(self):
        with self.assertRaises(Http404):
            self.view(debug=False)

    def test_with_debug_it_shows_english_and_hindi_side_by_side(self):
        from apps.core.middleware import TenantContext

        request = RequestFactory().get("/dev/type-sample/")
        request.user = self.w.head_a
        request.tenant = TenantContext(self.w.head_a, self.w.a, [self.w.a])
        with override_settings(DEBUG=True):
            page = TypeSampleView.as_view()(request).content.decode()
        self.assertEqual(page.count("<h1"), 3)  # the page title, plus one English and one Hindi sample heading
        self.assertIn('lang="hi"', page)
        self.assertIn("मासिक उपस्थिति पत्रक", page)
        self.assertIn("−₹500.00", page)
        self.assertIn("₹12,34,567.50", page)
