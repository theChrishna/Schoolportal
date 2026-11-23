"""Live search on the student list: same view, same permissions, same institute filter; only the results part."""

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from apps.core.roles import Role
from apps.core.tenancy import tenant_scope
from apps.core.tests.helpers import World, grant, make_student, make_user

LIVE = {"HTTP_HX_REQUEST": "true"}


class LiveSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = World()
        cls.registrar = make_user("registrar.a@example.test")
        grant(cls.registrar, Role.REGISTRAR, institute=cls.w.a)
        with tenant_scope(cls.w.a):
            make_student(admission_number="A-1", full_name="Asha Fakename", class_name="BA Year 1")
            make_student(admission_number="A-2", full_name="Bina Fakename", class_name="BA Year 2")
            for i in range(60):
                make_student(admission_number=f"A-9{i:02d}", full_name=f"Zed Fake {i:02d}", class_name="BA Year 1")
        with tenant_scope(cls.w.b):
            make_student(admission_number="B-1", full_name="Asha Otherinstitute", class_name="BA Year 1")

    def setUp(self):
        self.client.force_login(self.registrar)

    def live(self, **params):
        return self.client.get(reverse("students:list"), params, **LIVE)

    def test_live_request_gets_only_the_results_part(self):
        response = self.live(q="asha")
        self.assertNotContains(response, "<html")
        self.assertNotContains(response, 'id="student-search"')  # the search box is never sent back, so typing is never lost
        self.assertContains(response, "Asha Fakename")
        self.assertNotContains(response, "Bina Fakename")
        self.assertContains(response, 'hx-swap-oob="innerHTML"')
        self.assertContains(response, "1 student found")
        self.assertIn("HX-Request", response["Vary"])

    def test_full_page_and_live_results_give_the_same_students(self):
        full = self.client.get(reverse("students:list"), {"q": "fakename"})
        live = self.live(q="fakename")
        self.assertEqual([s.pk for s in full.context["rows"]], [s.pk for s in live.context["rows"]])
        self.assertContains(full, "<html")
        self.assertContains(full, 'role="status"')

    def test_live_results_never_show_another_institutes_students(self):
        response = self.live(q="asha", status="all")
        self.assertNotContains(response, "Asha Otherinstitute")
        self.assertNotContains(response, "B-1")
        self.assertEqual([s.full_name for s in response.context["rows"]], ["Asha Fakename"])

    def test_live_results_use_the_same_permission_check(self):
        hr = make_user("hr.only@example.test")
        grant(hr, Role.HR, institute=self.w.a)
        self.client.force_login(hr)
        self.assertEqual(self.live(q="asha").status_code, 403)
        self.client.logout()
        self.assertEqual(self.live(q="asha").status_code, 302)  # to the sign-in page

    def test_filters_and_paging_keep_the_search(self):
        page2 = self.live(q="zed", page="2")
        self.assertEqual(page2.context["page"].number, 2)
        self.assertContains(page2, "q=zed&page=1")  # paging links keep the search
        self.assertContains(page2, "Print this list")
        self.assertContains(page2, "q=zed&print=1")

    def test_back_button_and_printing_get_the_full_page(self):
        restore = self.client.get(reverse("students:list"), {"q": "asha"}, HTTP_HX_REQUEST="true",
                                  HTTP_HX_HISTORY_RESTORE_REQUEST="true")
        self.assertContains(restore, "<html")
        printed = self.live(q="asha", print="1")
        self.assertContains(printed, "<html")

    def test_htmx_is_self_hosted_with_a_pinned_version(self):
        self.assertIsNotNone(finders.find("vendor/htmx-2.0.11/htmx.min.js"))
        page = self.client.get(reverse("students:list"))
        self.assertContains(page, f"{settings.STATIC_URL}vendor/htmx-2.0.11/htmx.min.js")
        self.assertContains(page, '"historyCacheSize": 0')
        self.assertNotContains(page, "unpkg.com")
        self.assertNotContains(page, "cdn.")
