from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View

from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.students.models import Student
from apps.students.status import StudentStatus
from apps.academics.models import SchoolClass, Section
from apps.academics.services import current_year

from . import bulk, services
from .forms import BulkZipForm, DocumentTypeForm, RejectForm, ReplaceForm, UploadForm
from .models import BulkUpload, DocumentType


def _tab_url(student):
    return f"{reverse('students:detail', args=[student.pk])}?tab=documents"


def _document(request, student_pk, doc_pk):
    """A document of this student that this person may view; 404 otherwise (also for other categories)."""
    student = get_object_or_404(Student, pk=student_pk)
    document = get_object_or_404(services.visible_documents(request, student), pk=doc_pk)
    return student, document


def _form(request, form, title, back, submit, **extra):
    return render(request, "documents/form.html",
                  {"form": form, "title": title, "back_url": back, "submit": submit, **extra})


def tab_context(request, student):
    """Context for the Documents tab on the student profile."""
    documents = list(services.visible_documents(request, student))
    return {
        "documents": documents,
        "checklist": services.checklist(request, student, documents),
        "can_upload_documents": request.tenant.can(Perm.DOCUMENTS_UPLOAD)
        and services.uploadable_types(request).exists(),
        "verifiable_ids": {d.pk for d in documents if services.can_verify(request, d)},
        "replaceable_ids": {d.pk for d in documents if services.can_upload(request, d.document_type)},
    }


class UploadView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_UPLOAD

    def _page(self, request, student, form):
        return _form(request, form, _("Add a document: %(name)s") % {"name": student.full_name}, _tab_url(student), _("Save document"),
                     types=services.uploadable_types(request),
                     next_label=_("Save and add the next missing document"))

    def get(self, request, student_pk):
        student = get_object_or_404(Student, pk=student_pk)
        initial = {}
        if request.GET.get("type", "").isdigit():
            initial["document_type"] = request.GET["type"]
        form = UploadForm(initial=initial, types=services.uploadable_types(request))
        return self._page(request, student, form)

    def post(self, request, student_pk):
        student = get_object_or_404(Student, pk=student_pk)
        form = UploadForm(request.POST, request.FILES, types=services.uploadable_types(request))
        if form.is_valid():
            d = form.cleaned_data
            try:
                services.upload(request=request, student=student, document_type=d["document_type"],
                                checked=d["file"], title=d["title"])
            except services.NotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("%(kind)s was added.") % {"kind": d["document_type"].name})
                if request.POST.get("then") == "next":
                    missing = services.next_missing_type(request, student)
                    if missing is not None:
                        return redirect(f"{reverse('documents:upload', args=[student.pk])}?type={missing.pk}")
                    messages.info(request, _("All must-have documents of %(name)s are now added.") % {"name": student.full_name})
                return redirect(_tab_url(student))
        return self._page(request, student, form)


class ReplaceView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_UPLOAD

    def _get(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        if not services.can_upload(request, document.document_type):
            deny(request, "document category not allowed for upload")
        return student, document

    def get(self, request, student_pk, doc_pk):
        student, document = self._get(request, student_pk, doc_pk)
        return _form(request, ReplaceForm(), _("Upload a new copy of %(doc)s: %(name)s") % {"doc": document, "name": student.full_name},
                     _tab_url(student), _("Save the new copy"), note=_("The current copy is kept and can still be opened."))

    def post(self, request, student_pk, doc_pk):
        student, document = self._get(request, student_pk, doc_pk)
        form = ReplaceForm(request.POST, request.FILES)
        if form.is_valid():
            version = services.upload(request=request, student=student, document_type=document.document_type,
                                      checked=form.cleaned_data["file"], document=document)
            messages.success(request, _("Copy %(n)s of %(doc)s was added.") % {"n": version.version_number, "doc": document})
            return redirect(_tab_url(student))
        return _form(request, form, _("Upload a new copy of %(doc)s: %(name)s") % {"doc": document, "name": student.full_name},
                     _tab_url(student), _("Save the new copy"), note=_("The current copy is kept and can still be opened."))


class VerifyView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_VERIFY

    def get(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        version = document.current_version
        return render(request, "confirm.html", {
            "title": _("Mark %(doc)s of %(name)s as checked?") % {"doc": document, "name": student.full_name},
            "lines": [
                _("Mark it as checked only after you have opened copy %(n)s and seen that it is correct and readable.") % {"n": version.version_number if version else 1},
                _("Your name and today's date are saved with it."),
            ],
            "yes_label": _("Yes, mark as checked"),
            "back_url": _tab_url(student),
        })

    def post(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        try:
            services.verify(request=request, document=document)
            messages.success(request, _("%(doc)s is marked as checked.") % {"doc": document})
        except services.NotAllowed as exc:
            messages.error(request, str(exc))
        return redirect(_tab_url(student))


class RejectView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_VERIFY

    def get(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        return _form(request, RejectForm(), _("Mark as not acceptable: %(doc)s of %(name)s") % {"doc": document, "name": student.full_name}, _tab_url(student), _("Mark as not acceptable"),
                     danger=True)

    def post(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        form = RejectForm(request.POST)
        if form.is_valid():
            try:
                services.reject(request=request, document=document, reason=form.cleaned_data["reason"])
                messages.success(request, f"{document} rejected.")
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
            return redirect(_tab_url(student))
        return _form(request, form, _("Mark as not acceptable: %(doc)s of %(name)s") % {"doc": document, "name": student.full_name}, _tab_url(student), _("Mark as not acceptable"),
                     danger=True)


class HistoryView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_VIEW

    def get(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        versions = list(document.versions.select_related("uploaded_by", "reviewed_by"))
        numbers = {str(v.pk): v.version_number for v in versions}
        log = [(e, numbers.get(e.target_id)) for e in services.access_log([v.pk for v in versions])[:100]]
        return render(request, "documents/history.html", {
            "student": student, "document": document, "versions": versions, "log": log,
            "back_url": _tab_url(student),
        })


class OpenView(InstitutePermissionRequiredMixin, View):
    """Permission check, access log entry, then a redirect to a link valid for a minute."""

    permission_required = Perm.DOCUMENTS_VIEW

    def get(self, request, student_pk, doc_pk):
        _student, document = _document(request, student_pk, doc_pk)
        number = request.GET.get("version", "")
        if number.isdigit():
            version = get_object_or_404(document.versions, version_number=int(number))
        else:
            version = document.current_version
            if version is None:
                return redirect(_tab_url(document.student))
        response = HttpResponseRedirect(services.open_link(request=request, version=version))
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


# --- Document types ----------------------------------------------------------------


class TypeListView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_TYPES

    def get(self, request):
        return render(request, "documents/types.html", {"types": DocumentType.objects.all()})


class TypeStandardView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_TYPES

    def post(self, request):
        added = services.add_standard_types()
        services.audit.record("document_types_added", request=request, changes={"standard_types": added})
        messages.success(request, _("%(count)s kinds of documents were added.") % {"count": added})
        return redirect("documents:types")


class TypeEditView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_TYPES

    def _instance(self, pk):
        return get_object_or_404(DocumentType, pk=pk) if pk else DocumentType()

    def get(self, request, pk=None):
        instance = self._instance(pk)
        title = _("Change: %(name)s") % {"name": instance.name} if pk else _("Add a kind of document")
        return _form(request, DocumentTypeForm(instance=instance), title, reverse("documents:types"), _("Save"))

    def post(self, request, pk=None):
        instance = self._instance(pk)
        form = DocumentTypeForm(request.POST, instance=instance)
        if form.is_valid():
            saved = form.save()
            services.audit.record(f"document_type_{'updated' if pk else 'created'}", request=request,
                                  target=saved, changes={"fields": form.changed_data})
            messages.success(request, _("%(name)s was saved.") % {"name": saved.name})
            return redirect("documents:types")
        title = _("Change: %(name)s") % {"name": instance.name} if pk else _("Add a kind of document")
        return _form(request, form, title, reverse("documents:types"), _("Save"))



# --- Bulk upload (zip) -------------------------------------------------------------


class BulkStartView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_BULK_UPLOAD

    def _page(self, request, form):
        return render(request, "documents/bulk_start.html", {
            "form": form,
            "recent": BulkUpload.objects.select_related("uploaded_by")[:10],
            "types": services.uploadable_types(request),
        })

    def get(self, request):
        bulk.clear_expired_bulk_uploads()
        return self._page(request, BulkZipForm())

    def post(self, request):
        bulk.clear_expired_bulk_uploads()
        form = BulkZipForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                batch = bulk.create_preview(request=request, uploaded=form.cleaned_data["file"])
            except bulk.BulkFileError as exc:
                form.add_error("file", str(exc))
            else:
                return redirect("documents:bulk_preview", pk=batch.pk)
        return self._page(request, form)


class BulkPreviewView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_BULK_UPLOAD
    SHOW = 300

    def get(self, request, pk):
        bulk.clear_expired_bulk_uploads()
        batch = get_object_or_404(BulkUpload, pk=pk)
        rows = batch.rows
        ordered = ([r for r in rows if r["errors"]] + [r for r in rows if r["warnings"] and not r["errors"]]
                   + [r for r in rows if not r["errors"] and not r["warnings"]])
        return render(request, "documents/bulk_preview.html", {
            "batch": batch,
            "shown": ordered[: self.SHOW],
            "hidden_count": max(len(rows) - self.SHOW, 0),
            "ok_count": batch.row_count - batch.error_count,
            "student_count": len({r["student_id"] for r in rows if r["student_id"]}),
        })


class BulkConfirmView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_BULK_UPLOAD

    def post(self, request, pk):
        batch = get_object_or_404(BulkUpload, pk=pk)
        try:
            count = bulk.save(request=request, batch=batch)
        except bulk.BulkNotAllowed as exc:
            messages.error(request, str(exc))
            return redirect("documents:bulk_preview", pk=pk)
        messages.success(request, _("%(count)s documents from %(file)s were added. They are waiting to be checked.") % {"count": count, "file": batch.file_name})
        return redirect("documents:bulk")


class BulkCancelView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_BULK_UPLOAD

    def post(self, request, pk):
        bulk.cancel(request=request, batch=get_object_or_404(BulkUpload, pk=pk))
        messages.info(request, _("Cancelled. Nothing was saved and the zip file was deleted."))
        return redirect("documents:bulk")


# --- Report: students with missing documents ------------------------------------


class MissingDocumentsView(InstitutePermissionRequiredMixin, View):
    """Studying students who still miss must-have documents. Printable."""

    permission_required = Perm.DOCUMENTS_VIEW

    def get(self, request):
        class_name = request.GET.get("class", "")
        section = request.GET.get("section", "")
        students = Student.objects.filter(status=StudentStatus.ACTIVE)
        if class_name.isdigit():
            students = students.in_classes([int(class_name)])
        if section.isdigit():
            students = students.filter(enrolments__section_id=int(section), enrolments__year=current_year(),
                                       enrolments__ended_at__isnull=True)
        students = list(students.with_class().order_by("cur_position", "cur_class", "cur_section", "full_name")[:5000])
        missing = services.missing_by_student(request, students)
        rows = [(s, missing[s.pk]) for s in students if missing[s.pk]]
        found = ngettext("%(n)s of %(checked)s students still miss documents.",
                         "%(n)s of %(checked)s students still miss documents.", len(rows)) % {"n": len(rows), "checked": len(students)}
        return live_list(request, "documents/missing.html", "documents/_missing_results.html", {
            "rows": rows,
            "checked_count": len(students),
            "class_name": class_name,
            "section": section,
            "classes": SchoolClass.objects.filter(is_active=True),
            "sections": Section.objects.select_related("school_class"),
            "can_upload": request.tenant.can(Perm.DOCUMENTS_UPLOAD),
            "no_students": not Student.objects.exists(),
            "no_required_types": not DocumentType.objects.filter(is_required=True, is_active=True).exists(),
        }, found=found, nothing_yet=not Student.objects.exists()
            or not DocumentType.objects.filter(is_required=True, is_active=True).exists())
