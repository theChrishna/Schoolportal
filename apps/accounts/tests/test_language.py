from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class LanguageSwitchTests(TestCase):
    def test_choice_is_saved_per_user_and_used_on_next_visit(self):
        user = User.objects.create_user(email="clerk@example.test", password="fake-pass-123")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("home")), '<html lang="en">')

        response = self.client.post(reverse("accounts:language"), {"language": "hi", "next": "/"})
        self.assertRedirects(response, "/")
        user.refresh_from_db()
        self.assertEqual(user.language, "hi")

        self.client.cookies.clear()  # the saved choice, not the cookie, decides after sign-in
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("home")), '<html lang="hi">')

    def test_sign_in_page_remembers_choice_before_signing_in(self):
        self.client.post(reverse("accounts:language"), {"language": "hi", "next": "/accounts/login/"})
        self.assertContains(self.client.get(reverse("accounts:login")), '<html lang="hi">')

    def test_unknown_language_and_outside_links_are_ignored(self):
        response = self.client.post(reverse("accounts:language"), {"language": "xx", "next": "https://evil.test/"})
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("accounts:login")), '<html lang="en">')

    def test_switch_back_always_says_english(self):
        self.client.post(reverse("accounts:language"), {"language": "hi", "next": "/accounts/login/"})
        page = self.client.get(reverse("accounts:login"))
        self.assertRegex(page.content.decode(), r'lang="en">(<svg[^>]*>.*?</svg> )?English</button>')  # icon, then the word
