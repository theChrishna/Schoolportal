from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from apps.core import audit
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.onboarding import basics_missing
from apps.core.roles import Perm

from . import services
from .forms import AttendanceEntryForm, CorrectMarkForm, ExamForm, MoreAbsentForm, SheetUploadForm
from .models import Exam, ExamAttendance, Mark


class ViewExams(InstitutePermissionRequiredMixin):
    permission_required = Perm.EXAMS_VIEW


class EditExams(InstitutePermissionRequiredMixin):
    permission_required = Perm.EXAMS_EDIT


class ExamListView(ViewExams, View):
    def get(self, request):
        return render(request, "exams/list.html", {
            "exams": Exam.objects.all(),
            "can_edit": request.tenant.can(Perm.EXAMS_EDIT),
            "basics_missing": basics_missing(),  # an exam belongs to a year and a set of classes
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
    """Attendance part of the exam page."""
    done = services.classes_entered(exam)
    counts = {}
    rows = exam.attendance.filter(student__enrolments__year=exam.academic_year, student__enrolments__ended_at__isnull=True
                                  ).values("student__enrolments__school_class__name", "status")
    for row in rows:
        c = counts.setdefault(row["student__enrolments__school_class__name"], {"appeared": 0, "absent": 0})
        c[row["status"]] += 1
    classes = [(name, name in done, counts.get(name, {"appeared": 0, "absent": 0})) for name in exam.class_names]
    return {
        "classes": classes,
        "classes_left": services.classes_left(exam),
        "entries": exam.entries.select_related("entered_by", "sheet"),
        "sheets": exam.sheets.select_related("uploaded_by"),
        "absent_marks": exam.attendance.filter(status=Mark.ABSENT).select_related("student"),
        "sheet_form": SheetUploadForm(),
    }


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


# --- Attendance ---------------------------------------------------------------------------


class AttendanceEntryView(EditExams, View):
    """Type the absent students from the sheet, check the names, then save."""

    def _form(self, request, exam, data=None):
        return AttendanceEntryForm(data, classes=services.classes_left(exam), sheets=exam.sheets.all(),
                                   initial={"class_names": services.classes_left(exam)} if data is None else None)

    def _form_page(self, request, exam, form):
        return render(request, "exams/attendance_entry.html", {"exam": exam, "form": form})

    def get(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        if not services.classes_left(exam):
            messages.info(request, _("Attendance for every class of this exam is already entered."))
            return redirect(exam)
        return self._form_page(request, exam, self._form(request, exam))

    def post(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        form = self._form(request, exam, request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, exam, form)
        d = form.cleaned_data
        sheet = exam.sheets.filter(pk=d["sheet"]).first() if d["sheet"] else None
        check = services.check_absent(exam, d["class_names"], d["absent_numbers"])
        if step == "save" and check.ok:
            entry = services.save_entry(request=request, exam=exam, class_names=d["class_names"],
                                        absent_text=d["absent_numbers"], sheet=sheet)
            messages.success(request, _("Attendance saved: %(absent)s absent, %(appeared)s took the exam.") % {
                "absent": entry.absent_count, "appeared": entry.appeared_count})
            return redirect(exam)
        return render(request, "exams/attendance_check.html", {"exam": exam, "form": form, "check": check, "sheet": sheet,
                                                              "class_names": d["class_names"]})


class MoreAbsentView(EditExams, View):
    """Another sheet for classes already entered: type its absent students, check, then save."""

    def _form(self, exam, data=None):
        return MoreAbsentForm(data, classes=sorted(services.classes_entered(exam)), sheets=exam.sheets.all())

    def _form_page(self, request, exam, form):
        return render(request, "exams/more_absent.html", {"exam": exam, "form": form})

    def get(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        if not services.classes_entered(exam):
            return redirect("exams:attendance", pk=exam.pk)
        return self._form_page(request, exam, self._form(exam))

    def post(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        form = self._form(exam, request.POST)
        step = request.POST.get("step")
        if step == "edit" or not form.is_valid():
            return self._form_page(request, exam, form)
        d = form.cleaned_data
        sheet = exam.sheets.filter(pk=d["sheet"]).first() if d["sheet"] else None
        check = services.check_more_absent(exam, d["class_names"], d["absent_numbers"])
        if step == "save" and check.ok:
            entry = services.save_more_absent(request=request, exam=exam, class_names=d["class_names"],
                                              absent_text=d["absent_numbers"], sheet=sheet, sheet_name=d["sheet_name"])
            messages.success(request, _("%(count)s more students are now marked absent.") % {"count": entry.absent_count})
            return redirect(exam)
        return render(request, "exams/more_absent_check.html", {
            "exam": exam, "form": form, "check": check, "class_names": d["class_names"],
            "sheet_label": services.sheet_label(sheet, d["sheet_name"]),
        })


class SheetUploadView(EditExams, View):
    def post(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        form = SheetUploadForm(request.POST, request.FILES)
        if form.is_valid():
            services.upload_sheet(request=request, exam=exam, checked=form.cleaned_data["file"],
                                  title=form.cleaned_data["title"])
            messages.success(request, _("The attendance sheet was added."))
        else:
            for errors in form.errors.values():
                for e in errors:
                    messages.error(request, e)
        return redirect(exam)


class SheetOpenView(ViewExams, View):
    def get(self, request, pk, sheet_pk):
        exam = get_object_or_404(Exam, pk=pk)
        sheet = get_object_or_404(exam.sheets, pk=sheet_pk)
        response = HttpResponseRedirect(services.open_sheet_link(request=request, sheet=sheet))
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


class FindMarkView(EditExams, View):
    def get(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        number = request.GET.get("number", "").strip()
        mark = exam.attendance.filter(student__admission_number=number).first()
        if mark is None:
            messages.error(request, _("No attendance mark for admission number %(number)s in this exam.") % {"number": number or "—"})
            return redirect(exam)
        return redirect("exams:correct", pk=exam.pk, mark_pk=mark.pk)


class CorrectMarkView(EditExams, View):
    def _mark(self, pk, mark_pk):
        exam = get_object_or_404(Exam, pk=pk)
        return exam, get_object_or_404(ExamAttendance.objects.select_related("student"), exam=exam, pk=mark_pk)

    def _page(self, request, exam, mark, form):
        return render(request, "form_page.html", {
            "form": form, "back_url": exam.get_absolute_url(),
            "title": _("Correct a mark: %(name)s") % {"name": mark.student.full_name},
            "intro": [_("%(name)s (admission number %(number)s) is now marked: %(mark)s.") % {
                "name": mark.student.full_name, "number": mark.student.admission_number, "mark": mark.get_status_display()}],
            "submit": _("Save the corrected mark"),
        })

    def get(self, request, pk, mark_pk):
        exam, mark = self._mark(pk, mark_pk)
        return self._page(request, exam, mark, CorrectMarkForm(current=mark.status))

    def post(self, request, pk, mark_pk):
        exam, mark = self._mark(pk, mark_pk)
        form = CorrectMarkForm(request.POST, current=mark.status)
        if form.is_valid():
            try:
                services.correct_mark(request=request, attendance=mark, to_status=form.cleaned_data["to_status"],
                                      reason=form.cleaned_data["reason"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The mark was corrected."))
                return redirect(exam)
        return self._page(request, exam, mark, form)


class BlankSheetView(ViewExams, View):
    """A printable attendance sheet for one class, to mark on paper."""

    def get(self, request, pk):
        exam = get_object_or_404(Exam, pk=pk)
        class_name = request.GET.get("class", "")
        if class_name not in exam.class_names:
            class_name = exam.class_names[0] if exam.class_names else ""
        students = (services.students_in(exam, [class_name]).filter(status="active")
                    .with_class(exam.academic_year).order_by("cur_section", "full_name"))
        return render(request, "exams/blank_sheet.html", {"exam": exam, "class_name": class_name, "students": students})
