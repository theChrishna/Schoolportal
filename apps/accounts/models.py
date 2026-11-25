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
    # True when someone else (an administrator) set the password. The person must then
    # choose their own password at the next sign-in (apps/accounts/password.py).
    must_change_password = models.BooleanField(_("must choose a new password"), default=False)
    # The sidebar as a narrow strip of icons that opens on hover, Tab or a click (apps/accounts/menu.py).
    # Off by default: the full menu with words stays until the person chooses otherwise.
    narrow_menu = models.BooleanField(_("narrow menu"), default=False)
    # Light, dark, or the same as the computer (apps/accounts/appearance.py). Light until the person chooses.
    theme = models.CharField(_("appearance"), max_length=8, default="light",
                             choices=[("light", _("Light")), ("dark", _("Dark")), ("system", _("Match my computer"))])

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

    @classmethod
    def from_db(cls, db, field_names, values):
        user = super().from_db(db, field_names, values)
        user._password_on_load = user.__dict__.get("password")
        return user

    def save(self, *args, **kwargs):
        self.email = normalize_email_address(self.email)
        # Rule: a password set by someone else (admin reset, `changepassword`) must be
        # changed at the next sign-in. Not when the person changes it themselves, not for
        # seed commands (they set _skip_forced_change), and not for Django's automatic
        # re-hashing at sign-in (which saves with update_fields=["password"]).
        loaded = getattr(self, "_password_on_load", None)
        if (
            not self._state.adding
            and loaded is not None
            and self.password != loaded
            and kwargs.get("update_fields") is None
            and not getattr(self, "_skip_forced_change", False)
        ):
            self.must_change_password = True
        super().save(*args, **kwargs)
        self._password_on_load = self.password

    def __str__(self):
        return self.email
