from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from apps.core.mixins import InstitutePermissionRequiredMixin, deny
from apps.core.roles import Perm
from apps.students.models import Student

from . import services
from .forms import DocumentTypeForm, RejectForm, ReplaceForm, UploadForm
from .models import DocumentType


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
        return _form(request, form, f"Upload document: {student.full_name}", _tab_url(student), "Upload",
                     types=services.uploadable_types(request))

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
                messages.success(request, f"Uploaded {d['document_type'].name}.")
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
        return _form(request, ReplaceForm(), f"Replace {document}: {student.full_name}", _tab_url(student),
                     "Upload new version", note="The current file is kept in the document's history.")

    def post(self, request, student_pk, doc_pk):
        student, document = self._get(request, student_pk, doc_pk)
        form = ReplaceForm(request.POST, request.FILES)
        if form.is_valid():
            version = services.upload(request=request, student=student, document_type=document.document_type,
                                      checked=form.cleaned_data["file"], document=document)
            messages.success(request, f"Uploaded version {version.version_number} of {document}.")
            return redirect(_tab_url(student))
        return _form(request, form, f"Replace {document}: {student.full_name}", _tab_url(student),
                     "Upload new version", note="The current file is kept in the document's history.")


class VerifyView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_VERIFY

    def post(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        try:
            services.verify(request=request, document=document)
            messages.success(request, f"{document} verified.")
        except services.NotAllowed as exc:
            messages.error(request, str(exc))
        return redirect(_tab_url(student))


class RejectView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_VERIFY

    def get(self, request, student_pk, doc_pk):
        student, document = _document(request, student_pk, doc_pk)
        return _form(request, RejectForm(), f"Reject {document}: {student.full_name}", _tab_url(student), "Reject",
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
        return _form(request, form, f"Reject {document}: {student.full_name}", _tab_url(student), "Reject",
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
        _, document = _document(request, student_pk, doc_pk)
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
        messages.success(request, f"Added {added} standard document type{'s' if added != 1 else ''}.")
        return redirect("documents:types")


class TypeEditView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.DOCUMENTS_TYPES

    def _instance(self, pk):
        return get_object_or_404(DocumentType, pk=pk) if pk else DocumentType()

    def get(self, request, pk=None):
        instance = self._instance(pk)
        title = f"Edit {instance.name}" if pk else "Add document type"
        return _form(request, DocumentTypeForm(instance=instance), title, reverse("documents:types"), "Save")

    def post(self, request, pk=None):
        instance = self._instance(pk)
        form = DocumentTypeForm(request.POST, instance=instance)
        if form.is_valid():
            saved = form.save()
            services.audit.record(f"document_type_{'updated' if pk else 'created'}", request=request,
                                  target=saved, changes={"fields": form.changed_data})
            messages.success(request, f"Saved {saved.name}.")
            return redirect("documents:types")
        title = f"Edit {instance.name}" if pk else "Add document type"
        return _form(request, form, title, reverse("documents:types"), "Save")

