"""Test-only URLs: the real project URLs plus a page protected by a permission."""

from django.http import HttpResponse
from django.urls import path
from django.views import View

from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from config.urls import urlpatterns as project_urlpatterns

from .models import Note


class NoteListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STUDENTS_VIEW

    def get(self, request):
        return HttpResponse(", ".join(n.title for n in Note.objects.order_by("title")))


urlpatterns = [
    path("test-notes/", NoteListView.as_view(), name="test_notes"),
    *project_urlpatterns,
]
