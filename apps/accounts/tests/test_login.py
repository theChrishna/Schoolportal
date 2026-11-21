from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()

PASSWORD = "fake-Pass-for-tests-42"


class LoginPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(email="head@example.test", password=PASSWORD)
        cls.login_url = reverse("accounts:login")
        cls.logout_url = reverse("accounts:logout")
        cls.home_url = reverse("home")

    def test_login_page_renders_with_email_field(self):
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "registration/login.html")
        self.assertContains(response, 'type="email"')
        self.assertContains(response, "Sign in")

    def test_home_requires_login(self):
        response = self.client.get(self.home_url)
        self.assertRedirects(response, f"{self.login_url}?next={self.home_url}")

    def test_login_with_correct_email_and_password(self):
        response = self.client.post(
            self.login_url, {"username": "head@example.test", "password": PASSWORD}
        )
        self.assertRedirects(response, self.home_url)
        home = self.client.get(self.home_url)
        self.assertContains(home, "head@example.test")

    def test_login_email_is_case_insensitive(self):
        response = self.client.post(
            self.login_url, {"username": "Head@Example.TEST", "password": PASSWORD}
        )
        self.assertRedirects(response, self.home_url)

    def test_login_with_wrong_password_shows_error(self):
        response = self.client.post(
            self.login_url, {"username": "head@example.test", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The email address or password is not right.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_with_unknown_email_shows_same_error(self):
        response = self.client.post(
            self.login_url, {"username": "nobody@example.test", "password": PASSWORD}
        )
        self.assertContains(response, "The email address or password is not right.")

    def test_inactive_user_cannot_log_in(self):
        User.objects.create_user(email="left@example.test", password=PASSWORD, is_active=False)
        response = self.client.post(
            self.login_url, {"username": "left@example.test", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_redirects_to_next(self):
        response = self.client.post(
            f"{self.login_url}?next=/admin/",
            {"username": "head@example.test", "password": PASSWORD, "next": "/admin/"},
        )
        self.assertRedirects(response, "/admin/", fetch_redirect_response=False)

    def test_login_ignores_external_next(self):
        response = self.client.post(
            self.login_url,
            {"username": "head@example.test", "password": PASSWORD, "next": "https://evil.test/"},
        )
        self.assertRedirects(response, self.home_url)

    def test_signed_in_user_visiting_login_is_sent_home(self):
        self.client.force_login(self.user)
        response = self.client.get(self.login_url)
        self.assertRedirects(response, self.home_url)

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get(self.logout_url)
        self.assertEqual(response.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

    def test_logout_by_post(self):
        self.client.force_login(self.user)
        response = self.client.post(self.logout_url)
        self.assertRedirects(response, self.login_url)
        self.assertNotIn("_auth_user_id", self.client.session)
