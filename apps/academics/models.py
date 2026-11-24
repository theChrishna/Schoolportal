"""
Academic years, classes, sections, and each student's class for each year (Enrolment).

A student's class is never typed on the student record: it comes from their enrolment
in the current year, so moving up each year keeps the history.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel


class AcademicYear(TenantModel):
    name = models.CharField(_("name of the year"), max_length=9, help_text=_("For example: 2026-27"))
    # Each institute sets its own dates; a year created from older records has none yet.
    start_date = models.DateField(_("first day"), null=True, blank=True)
    end_date = models.DateField(_("last day"), null=True, blank=True)
    is_current = models.BooleanField(_("current year"), default=False)
    is_closed = models.BooleanField(_("closed"), default=False)

    class Meta:
        ordering = ["-name"]
        constraints = [
            models.UniqueConstraint(fields=["institute", "name"], name="academics_year_name_unique"),
            models.UniqueConstraint(fields=["institute"], condition=Q(is_current=True), name="academics_one_current_year"),
        ]

    def __str__(self):
        return self.name

    @property
    def dates_set(self):
        return bool(self.start_date and self.end_date)


class SchoolClass(TenantModel):
    name = models.CharField(_("name of the class"), max_length=50, help_text=_("For example: BA Year 1"))
    position = models.PositiveSmallIntegerField(_("position in lists"), default=100)
    next_class = models.ForeignKey("self", verbose_name=_("moves up to"), on_delete=models.PROTECT, null=True,
                                   blank=True, related_name="+")
    is_last = models.BooleanField(_("last class of the course"), default=False,
                                  help_text=_("Students of this class complete the course instead of moving up."))
    is_active = models.BooleanField(_("in use"), default=True)

    class Meta:
        ordering = ["position", "name"]
        verbose_name = _("class")
        verbose_name_plural = _("classes")
        constraints = [models.UniqueConstraint(fields=["institute", "name"], name="academics_class_name_unique")]

    def __str__(self):
        return self.name


class Section(TenantModel):
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="sections")
    name = models.CharField(_("name of the section"), max_length=20, help_text=_("For example: A"))

    class Meta:
        ordering = ["school_class__position", "school_class__name", "name"]
        constraints = [models.UniqueConstraint(fields=["school_class", "name"], name="academics_section_unique")]

    def __str__(self):
        return f"{self.school_class.name} – {self.name}"


class Enrolment(TenantModel):
    """A student's class and section for one academic year. Never edited: a change ends it and adds a new one."""

    class How(models.TextChoices):
        ADMITTED = "admitted", _("Admitted")
        TRANSFERRED_IN = "transferred_in", _("Transferred in mid-year")
        MOVED_UP = "moved_up", _("Moved up")
        REPEATING = "repeating", _("Repeating the class")
        BY_HAND = "by_hand", _("Changed by hand")
        CONVERTED = "converted", _("From the old class names")

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="enrolments")
    year = models.ForeignKey(AcademicYear, on_delete=models.PROTECT, related_name="enrolments")
    school_class = models.ForeignKey(SchoolClass, on_delete=models.PROTECT, related_name="enrolments")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, null=True, blank=True, related_name="enrolments")
    how = models.CharField(max_length=20, choices=How.choices, default=How.ADMITTED)
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-year__name", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["student", "year"], condition=Q(ended_at__isnull=True),
                                    name="academics_one_enrolment_per_year"),
        ]

    def __str__(self):
        return f"{self.year}: {self.label}"

    @property
    def label(self):
        return f"{self.school_class.name} – {self.section.name}" if self.section_id else self.school_class.name

    def end(self, user):
        self.ended_at = timezone.now()
        self.ended_by = user
        self.save(update_fields=["ended_at", "ended_by", "updated_at"])
