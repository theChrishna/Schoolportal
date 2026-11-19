from django.db import models

from apps.core.models import TenantModel


class Note(TenantModel):
    """Stand-in for a real business table (students, fees...) in tenant tests."""

    title = models.CharField(max_length=100)

    def __str__(self):
        return self.title
