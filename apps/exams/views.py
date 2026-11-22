from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from apps.core import audit
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm

from .forms import ExamForm
from .models import Exam


class ViewExams(InstitutePermissionRequiredMixin):
    permission_required = Perm.EXAMS_VIEW


class EditExams(InstitutePermissionRequiredMixin):
    permission_required = Perm.EXAMS_EDIT


class ExamListView(ViewExams, View):
    def get(self, request):
        return render(request, "exams/list.html", {
            "exams": Exam.objects.all(),
            "can_edit": request.tenant.can(Perm.EXAMS_EDIT),
        })


class ExamDetailView(ViewExams, View):
    def get(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        return render(request, "exams/detail.html", {
            "exam": exam,
            "can_edit": request.tenant.can(Perm.EXAMS_EDIT),
            **exam_detail_extra(request, exam),
        })


def exam_detail_extra(request, exam):
    """Hook for attendance details (added with attendance entry)."""
    return {}


class ExamEditView(EditExams, View):
    def _page(self, request, form, exam):
        title = _("Change the exam: %(name)s") % {"name": exam.name} if exam.pk else _("Add an exam")
        back = exam.get_absolute_url() if exam.pk else reverse("exams:list")
        return render(request, "form_page.html", {"form": form, "title": title, "back_url": back,
                                                  "submit": _("Save the exam")})

    def get(self, request, pk=None):
        exam = get_object_or_404(Exam, pk=pk) if pk else Exam()
        return self._page(request, ExamForm(instance=exam), exam)

    def post(self, request, pk=None):
        exam = get_object_or_404(Exam, pk=pk) if pk else Exam(created_by=request.user)
        form = ExamForm(request.POST, instance=exam)
        if form.is_valid():
            saved = form.save()
            audit.record("exam_updated" if pk else "exam_created", request=request, target=saved,
                         changes={"fields": form.changed_data})
            messages.success(request, _("The exam %(name)s was saved.") % {"name": saved.name})
            return redirect(saved)
        return self._page(request, form, exam)
