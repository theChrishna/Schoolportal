from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.db.models.functions import Lower

from .managers import UserManager, normalize_email_address


class User(AbstractUser):
    """
    One login per person, identified by email.

    Only the chairman, institute heads and office staff log in.
    Group, Institute, Membership and roles are added in step 2.
    """

    username = None
    email = models.EmailField(_("email address"), unique=True)
    # Screen language chosen by this person (see settings.LANGUAGES).
    language = models.CharField(_("language"), max_length=10, default="en")

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        constraints = [
            # Database-level guard: emails differing only by letter case are rejected,
            # even if a code path bypasses User.save() (e.g. bulk_create or raw SQL).
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_lower_uniq",
                violation_error_message=_("Someone already uses this email address."),
            ),
        ]

    def clean(self):
        super().clean()
        self.email = normalize_email_address(self.email)

    def save(self, *args, **kwargs):
        self.email = normalize_email_address(self.email)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email
