from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

User = get_user_model()


class UserModelTests(TestCase):
    def test_create_user_by_email(self):
        user = User.objects.create_user(email="clerk@example.test", password="fake-pass-123")
        self.assertEqual(user.email, "clerk@example.test")
        self.assertTrue(user.check_password("fake-pass-123"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(hasattr(user, "username") and user.username)

    def test_email_is_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="fake-pass-123")

    def test_manager_lowercases_and_trims_email(self):
        user = User.objects.create_user(email="  Head.Office@Example.TEST ", password="x")
        self.assertEqual(user.email, "head.office@example.test")

    def test_save_lowercases_email(self):
        user = User(email="Accounts@Example.test")
        user.set_password("x")
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.email, "accounts@example.test")

    def test_duplicate_email_with_different_case_is_rejected(self):
        User.objects.create_user(email="hr@example.test", password="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(email="HR@Example.test", password="x")

    def test_database_constraint_rejects_case_duplicate_even_without_save(self):
        # bulk_create skips User.save(), so lowercasing in code does not run.
        # The functional unique constraint on Lower(email) must still block it.
        User.objects.create_user(email="registrar@example.test", password="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([User(email="Registrar@Example.TEST", password="!")])

    def test_natural_key_lookup_ignores_case(self):
        user = User.objects.create_user(email="chairman@example.test", password="x")
        self.assertEqual(User.objects.get_by_natural_key("Chairman@EXAMPLE.test"), user)

    def test_create_superuser(self):
        admin = User.objects.create_superuser(email="admin@example.test", password="x")
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_create_superuser_requires_flags(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(email="a@example.test", password="x", is_staff=False)
        with self.assertRaises(ValueError):
            User.objects.create_superuser(email="b@example.test", password="x", is_superuser=False)

    def test_str_is_email(self):
        user = User.objects.create_user(email="staff@example.test", password="x")
        self.assertEqual(str(user), "staff@example.test")
