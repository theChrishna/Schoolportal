from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.models import TenantModel


class Exam(TenantModel):
    """A main university exam that students of some classes must sit."""

    name = models.CharField(_("name of the exam"), max_length=200,
                            help_text=_("For example: BA Part I University Exam 2027"))
    academic_year = models.CharField(_("academic year"), max_length=9, help_text=_("For example: 2026-27"))
    start_date = models.DateField(_("first day of the exam"))
    end_date = models.DateField(_("last day of the exam"), null=True, blank=True)
    # Plain class names, as on the student records (a Class table comes later, see docs/TODO.md).
    class_names = models.JSONField(_("classes that sit this exam"), default=list)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-start_date", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("exams:detail", args=[self.pk])
