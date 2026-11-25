import re

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views import View

from apps.core.exports import XLSX_CONTENT_TYPE
from apps.core.live import live_list
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm
from apps.documents.services import checklist_rows
from apps.documents.views import tab_context as documents_tab_context
from apps.fees.student_views import tab_context as fees_tab_context
from apps.scholarships.views import tab_context as scholarships_tab_context

from . import importer, services
from .forms import AddGuardianForm, GuardianForm, ImportUploadForm, NewStudentForm, StatusChangeForm, StudentForm
from .models import Guardian, Student, StudentGuardian, StudentImport
from .status import StudentStatus, allowed_next
from apps.academics.models import SchoolClass, Section
from apps.academics.services import NotAllowed as AcademicsNotAllowed
from apps.academics.forms import ChangeClassForm
from apps.academics.services import change_class, choice_value, current_year
from apps.core.onboarding import basics_missing

PAGE_SIZE = 50
PRINT_LIMIT = 3000  # rows on one printable list


class ViewStudents(InstitutePermissionRequiredMixin):
    permission_required = Perm.STUDENTS_VIEW


class EditStudents(InstitutePermissionRequiredMixin):
    permission_required = Perm.STUDENTS_EDIT


class ImportStudents(InstitutePermissionRequiredMixin):
    permission_required = Perm.STUDENTS_IMPORT


def _class_options():
    return list(SchoolClass.objects.filter(is_active=True)), list(Section.objects.select_related("school_class"))


# --- List and profile ---------------------------------------------------------


class StudentListView(ViewStudents, View):
    STATUS_FILTERS = [
        ("active", StudentStatus.ACTIVE.label),
        ("left", StudentStatus.LEFT.label),
        ("alumni", StudentStatus.ALUMNI.label),
        ("all", gettext_lazy("All students")),
        ("entered_in_error", StudentStatus.ENTERED_IN_ERROR.label),
    ]

    def get(self, request):
        q = request.GET.get("q", "").strip()
        status = request.GET.get("status", "active")
        class_name = request.GET.get("class", "")
        section = request.GET.get("section", "")

        students = Student.objects.prefetch_related(
            Prefetch(
                "guardian_links",
                queryset=StudentGuardian.objects.filter(is_primary_contact=True).select_related("guardian"),
                to_attr="primary_links",
            )
        )
        if status == "all":
            students = students.exclude(status=StudentStatus.ENTERED_IN_ERROR)
        elif status in StudentStatus.values:
            students = students.filter(status=status)
        else:
            status = "active"
            students = students.filter(status=status)
        if class_name.isdigit():
            students = students.in_classes([int(class_name)])
        if section.isdigit():
            students = students.filter(enrolments__section_id=int(section), enrolments__year=current_year(),
                                       enrolments__ended_at__isnull=True)
        if q:
            match = Q(full_name__icontains=q) | Q(admission_number__icontains=q)
            digits = re.sub(r"\D", "", q)
            if len(digits) >= 4:
                match |= Q(guardian_links__guardian__phone__contains=digits) | Q(phone__contains=digits)
            students = students.filter(match).distinct()

        print_mode = request.GET.get("print") == "1"
        # A printed list is grouped by class and section; the screen list is by name.
        order = ("cur_position", "cur_class", "cur_section", "full_name") if print_mode else ("full_name", "admission_number")
        students = students.with_class()
        ordered = students.order_by(*order)
        if print_mode:
            page = None
            rows = list(ordered[:PRINT_LIMIT])
            total = ordered.count()
        else:
            page = Paginator(ordered, PAGE_SIZE).get_page(request.GET.get("page"))
            rows, total = page.object_list, page.paginator.count
        classes, sections = _class_options()
        # Live search asks this same view (same permission check and institute filter) and gets only the results.
        return live_list(request, "students/list.html", "students/_results.html", {
            "page": page,
            "rows": rows,
            "total": total,
            "print_mode": print_mode,
            "print_limit": PRINT_LIMIT,
            "q": q,
            "status": status,
            "status_filters": self.STATUS_FILTERS,
            "class_name": class_name,
            "section": section,
            "classes": classes,
            "sections": sections,
            "can_edit": request.tenant.can(Perm.STUDENTS_EDIT),
            "basics_missing": basics_missing(),
        }, found=ngettext("%(n)s student found", "%(n)s students found", total) % {"n": total}, allow_live=not print_mode,
            nothing_yet=not Student.objects.exists())


class StudentDetailView(ViewStudents, View):
    TABS = [
        ("details", gettext_lazy("Details"), Perm.STUDENTS_VIEW),
        ("documents", gettext_lazy("Documents"), Perm.DOCUMENTS_VIEW),
        ("fees", gettext_lazy("Fees"), Perm.FEES_VIEW),
        ("scholarship", gettext_lazy("Scholarship"), Perm.SCHOLARSHIPS_VIEW),
    ]

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        tabs = [(key, label) for key, label, perm in self.TABS if request.tenant.can(perm)]
        tab = request.GET.get("tab", "details")
        if tab not in dict(tabs):
            tab = "details"
        extra = documents_tab_context(request, student) if tab == "documents" else {}
        if tab == "scholarship":
            extra = scholarships_tab_context(request, student)
        if tab == "fees":
            extra = fees_tab_context(request, student)
        return render(request, "students/detail.html", {
            **extra,
            "student": student,
            "tabs": tabs,
            "tab": tab,
            "links": student.guardian_links.select_related("guardian"),
            "history": student.status_changes.select_related("changed_by"),
            "class_history": student.enrolments.select_related("year", "school_class", "section", "created_by")
                                               .order_by("-year__name", "-created_at"),
            "can_edit": request.tenant.can(Perm.STUDENTS_EDIT),
            "can_change_status": bool(allowed_next(student.status)),
        })


# --- Add / edit ---------------------------------------------------------------


def _form_page(request, form, title, back_url, submit=None, extra=None):
    submit = submit or _("Save")
    classes, sections = _class_options()
    ctx = {"form": form, "title": title, "back_url": resolve_url(back_url), "submit": submit,
           "classes": classes, "sections": sections}
    ctx.update(extra or {})
    return render(request, "students/form.html", ctx)


def _raw_class(value):
    """The class chosen in the form, before the form is checked (None if empty or not a class)."""
    from apps.academics.services import parse_class_choice

    try:
        return parse_class_choice(value)[0] if value else None
    except (ValueError, SchoolClass.DoesNotExist, Section.DoesNotExist):
        return None


def _raw_date(value):
    """The date typed in the form (DD-MM-YYYY), before the form is checked, or None."""
    from django.core.exceptions import ValidationError

    from apps.core.fields import DateDMYField

    try:
        return DateDMYField(required=False).clean(value or "")
    except ValidationError:
        return None


def _joined(year, admission_date):
    from types import SimpleNamespace

    from apps.fees.services import joining_date

    return joining_date(SimpleNamespace(admission_date=admission_date), year) if year else None


def _fees_form(request, data, class_value, admission_date=None, initial_takes=()):
    from apps.fees.forms import AgreedTotalForm

    year = current_year()
    return AgreedTotalForm(data, year=year, school_class=_raw_class(class_value), joined=_joined(year, admission_date),
                           can_agree=request.tenant.can(Perm.FEES_AGREE),
                           takes=None if data is not None else set(initial_takes))


class StudentCreateView(EditStudents, View):
    """
    Add a student (a new admission): details, class for the current year, the fee for the year ("Same as the fee
    structure", or one agreed total for people with fees.agree), and a first parent or guardian. An agreed total gets a
    short check page first. After saving, a person who collects fees goes straight to Collect fees for the first
    payment. "Save and add the next student" keeps class, section and admission date.
    """

    KEEP = ("class_choice", "admission_date")

    def _page(self, request, form, fees):
        from apps.fees.agreements import fee_part

        classes, sections = _class_options()
        return render(request, "students/create.html", {
            "form": form, "title": _("Add a student"), "back_url": resolve_url("students:list"), "submit": _("Save student"),
            "next_label": _("Save and add the next student"), "classes": classes, "sections": sections, **fee_part(fees)})

    def get(self, request):
        initial = {k: request.GET[k][:50] for k in self.KEEP if request.GET.get(k)}
        return self._page(request, NewStudentForm(initial=initial),
                          _fees_form(request, None, initial.get("class_choice"), _raw_date(initial.get("admission_date"))))

    def post(self, request):
        from apps.fees import agreements
        from apps.fees.admission import admit
        from apps.fees.models import FeeAgreement
        from apps.fees.services import NotAllowed as FeesNotAllowed

        form = NewStudentForm(request.POST)
        fees = _fees_form(request, request.POST, request.POST.get("class_choice"), _raw_date(request.POST.get("admission_date")))
        valid = form.is_valid()
        valid = fees.is_valid() and valid
        if not valid or request.POST.get("step") == "edit":
            return self._page(request, form, fees)
        school_class, section = form.cleaned_data["class_choice"]
        year = current_year()
        how = form.cleaned_data["admission_type"]
        if fees.basis == FeeAgreement.Basis.AGREED and request.POST.get("step") != "save":
            joined = _joined(year, form.cleaned_data.get("admission_date"))
            p = agreements.plan(year=year, school_class=school_class, takes=fees.takes, joined=joined, basis=fees.basis,
                                total=fees.agreed_total, by_kind=fees.by_kind)
            hidden = [(k, v) for k in request.POST for v in request.POST.getlist(k) if k not in ("csrfmiddlewaretoken", "step")]
            d = fees.cleaned_data
            reason = f"{dict(fees.fields['reason_kind'].choices)[d['reason_kind']]}: {d['reason']}" if d.get("reason") else ""
            return render(request, "students/admission_check.html", {
                "hidden": hidden, "name": form.cleaned_data["full_name"], "number": form.cleaned_data["admission_number"],
                "class_name": section or school_class, "how": dict(form.fields["admission_type"].choices)[how],
                "reason": reason, **agreements.check_context(plan=p, year=year, how=how, joined=joined)})
        data = {f: form.cleaned_data[f] for f in StudentForm.Meta.fields + ["status"]}
        try:
            student, agreement = admit(request=request, data=data, guardian=form.guardian_data(), school_class=school_class,
                                       section=section, how=how, year=year, takes=fees.takes_heads(), basis=fees.basis,
                                       total=fees.agreed_total, by_kind=fees.by_kind,
                                       reason_kind=fees.cleaned_data.get("reason_kind", ""),
                                       reason=fees.cleaned_data.get("reason", ""))
        except (AcademicsNotAllowed, FeesNotAllowed) as exc:
            form.add_error(None, str(exc))
            return self._page(request, form, fees)
        done = _("%(name)s was added.") % {"name": student.full_name}
        if agreement is not None and not agreement.at_structure:
            done += " " + (_("The agreed total is waiting for approval; until then the fee structure is owed.")
                           if agreement.status == agreement.Status.WAITING else _("The agreed total took effect."))
        if request.POST.get("then") == "next":
            messages.success(request, done + " " + _("Now add the next student."))
            keep = {"class_choice": request.POST.get("class_choice", "")}
            if student.admission_date:
                keep["admission_date"] = student.admission_date.strftime("%d-%m-%Y")
            return redirect(f"{reverse('students:create')}?{urlencode({k: v for k, v in keep.items() if v})}")
        if request.tenant.can(Perm.FEES_COLLECT) and student.charges.exists():
            # The first deposit is a normal receipt at Collect fees, never a record without one. Not taking it now is fine.
            messages.success(request, done + " " + _("Take the first payment now, or open the student's page."))
            return redirect(f"{reverse('finance:collect', args=[student.pk])}?after=admission")
        messages.success(request, done)
        return redirect("students:detail", pk=student.pk)


class AdmissionFeesView(EditStudents, View):
    """
    The fee part of "Add a student", worked out again when the class, the date of admission or an optional fee
    changes (nothing is saved). It is shown as a fresh form, with what was typed kept: no error messages while the
    person is still typing. A ticked "Same as the fee structure" follows the new standard total; a typed total equal
    to it ticks the box again.
    """

    def post(self, request):
        from apps.fees.agreements import fee_part
        from apps.fees.forms import AgreedTotalForm

        year = current_year()
        typed_form = AgreedTotalForm(request.POST, year=year, school_class=_raw_class(request.POST.get("class_choice")),
                                     joined=_joined(year, _raw_date(request.POST.get("admission_date"))),
                                     can_agree=request.tenant.can(Perm.FEES_AGREE))
        typed = typed_form.typed()
        same = typed["same"] or (not typed["advanced"] and typed["total"] == typed_form.standard_total)
        by_kind = {k: v for k, v in typed["by_kind"].items() if v is not None}
        fees = AgreedTotalForm(None, year=year, school_class=typed_form.school_class, joined=typed_form.joined,
                               can_agree=typed_form.can_agree, takes=typed_form.takes,
                               start={"same": same, "total": typed["total"], "advanced": typed["advanced"], "by_kind": by_kind},
                               initial={"reason_kind": request.POST.get("reason_kind", ""), "reason": request.POST.get("reason", "")})
        return render(request, "fees/_admission_fees.html", fee_part(fees))


class StudentUpdateView(EditStudents, View):
    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return _form_page(request, StudentForm(instance=student), _("Change details: %(name)s") % {"name": student.full_name}, student, _("Save changes"))

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = StudentForm(request.POST, instance=student)
        if form.is_valid():
            form.save()
            services.record_update(request, student, form.changed_data)
            messages.success(request, _("The changes were saved."))
            return redirect("students:detail", pk=student.pk)
        return _form_page(request, form, _("Change details: %(name)s") % {"name": student.full_name}, student, _("Save changes"))


class StudentClassView(EditStudents, View):
    """Change class or section in the current year (a new class record; the old one stays in the history)."""

    def _page(self, request, form, student):
        year = current_year()
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("students:detail", args=[student.pk]), "submit": _("Save the new class"),
            "title": _("Change class or section: %(name)s") % {"name": student.full_name},
            "intro": [_("Now: %(cls)s in %(year)s.") % {"cls": student.class_section, "year": year.name if year else "—"},
                      _("Use this when a student changes section, or the class was entered wrongly. "
                        "Moving everyone up at the end of the year is done on Setup.")],
        })

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return self._page(request, ChangeClassForm(initial={"class_choice": choice_value(student.current_enrolment)}), student)

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = ChangeClassForm(request.POST)
        if form.is_valid():
            school_class, section = form.cleaned_data["class_choice"]
            try:
                change_class(request=request, student=student, school_class=school_class, section=section,
                             reason=form.cleaned_data["reason"])
            except AcademicsNotAllowed as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The class is now: %(cls)s.") % {"cls": student.class_section})
                return redirect("students:detail", pk=student.pk)
        return self._page(request, form, student)


def _cancel_offer(request, student):
    """After "Left the institute": offer to cancel the fee instalments not yet due (with a check step)."""
    from apps.fees import accounts as fee_accounts

    year = current_year()
    if student.status != StudentStatus.LEFT or year is None or not request.tenant.can(Perm.FEES_APPROVE):
        return None
    if not fee_accounts.cancellable(student, year, after=fee_accounts.leaving_date(student)):
        return None
    messages.info(request, _("This student has fee instalments that are not due yet. You can cancel them below, "
                             "or go back to keep them."))
    return f"{reverse('fees:cancel', args=[student.pk])}?{urlencode({'year': year.pk, 'leaving': 1})}"


class StudentStatusView(EditStudents, View):
    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return _form_page(request, StatusChangeForm(student=student), _("Update study status: %(name)s") % {"name": student.full_name},
                          student, _("Save the new study status"), {"student": student})

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = StatusChangeForm(request.POST, student=student)
        if form.is_valid():
            d = form.cleaned_data
            try:
                services.change_status(request=request, student=student, to_status=d["to_status"],
                                       effective_date=d["effective_date"], reason=d["reason"])
            except services.StatusChangeRefused as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("The study status is now: %(status)s.") % {"status": student.get_status_display()})
                offer = _cancel_offer(request, student)
                if offer:
                    return redirect(offer)
                return redirect("students:detail", pk=student.pk)
        return _form_page(request, form, _("Update study status: %(name)s") % {"name": student.full_name}, student,
                          _("Save the new study status"), {"student": student})


# --- Guardians ----------------------------------------------------------------


class GuardianAddView(EditStudents, View):
    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return _form_page(request, AddGuardianForm(), _("Add a parent or guardian: %(name)s") % {"name": student.full_name}, student, _("Save parent or guardian"),
                          {"next_label": _("Save and add another parent or guardian")})

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        form = AddGuardianForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            guardian, created = services.find_or_create_guardian(
                full_name=d["full_name"], phone=d["phone"],
                alt_phone=d["alt_phone"], email=d["email"], address=d["address"],
            )
            link, linked = services.link_guardian(student, guardian, d["relation"], d["is_primary_contact"])
            if linked:
                services.audit.record("guardian_linked", request=request, target=student,
                                      changes={"guardian_id": guardian.pk, "new_guardian": created})
            if not created:
                others = [s.full_name for s in guardian.students.exclude(pk=student.pk)]
                if others:
                    messages.info(request, _("%(name)s was already in the records (parent or guardian of %(others)s), so that record was used.") % {"name": guardian.full_name, "others": ", ".join(others)})
                else:
                    messages.info(request, _("%(name)s was already in the records, so that record was used.") % {"name": guardian.full_name})
            else:
                messages.success(request, _("%(name)s was added.") % {"name": guardian.full_name})
            if request.POST.get("then") == "next":
                return redirect("students:guardian_add", pk=student.pk)
            return redirect("students:detail", pk=student.pk)
        return _form_page(request, form, _("Add a parent or guardian: %(name)s") % {"name": student.full_name}, student, _("Save parent or guardian"),
                          {"next_label": _("Save and add another parent or guardian")})


class GuardianUpdateView(EditStudents, View):
    def _extra(self, guardian):
        return {"note": _("Changes apply to every student of this parent or guardian: %(names)s") % {
            "names": ", ".join(s.full_name for s in guardian.students.all())}}

    def get(self, request, pk):
        guardian = get_object_or_404(Guardian, pk=pk)
        back = request.GET.get("student")
        return _form_page(request, GuardianForm(instance=guardian), _("Change details: %(name)s") % {"name": guardian.full_name},
                          _back(back), extra=self._extra(guardian))

    def post(self, request, pk):
        guardian = get_object_or_404(Guardian, pk=pk)
        form = GuardianForm(request.POST, instance=guardian)
        back = request.GET.get("student")
        if form.is_valid():
            form.save()
            services.record_update(request, guardian, form.changed_data)
            messages.success(request, _("The changes were saved."))
            return redirect(_back(back))
        return _form_page(request, form, _("Change details: %(name)s") % {"name": guardian.full_name}, _back(back),
                          extra=self._extra(guardian))


def _back(student_id):
    if student_id and student_id.isdigit() and Student.objects.filter(pk=student_id).exists():
        return Student.objects.get(pk=student_id)
    return "students:list"


class GuardianUnlinkView(EditStudents, View):
    def get(self, request, pk, link_pk):
        link = get_object_or_404(StudentGuardian.objects.select_related("student", "guardian"), pk=link_pk, student_id=pk)
        return render(request, "confirm.html", {
            "title": _("Remove %(guardian)s from %(student)s?") % {"guardian": link.guardian.full_name, "student": link.student.full_name},
            "lines": [
                _("%(guardian)s will no longer be shown as a parent or guardian of %(student)s.") % {"guardian": link.guardian.full_name, "student": link.student.full_name},
                _("Their record is kept, and they stay linked to any other children."),
            ],
            "yes_label": _("Yes, remove"),
            "back_url": link.student.get_absolute_url(),
            "danger": True,
        })

    def post(self, request, pk, link_pk):
        link = get_object_or_404(StudentGuardian.objects.select_related("student"), pk=link_pk, student_id=pk)
        name = link.guardian.full_name
        services.unlink_guardian(request=request, link=link)
        messages.success(request, _("%(name)s is no longer linked to this student. Their record is kept.") % {"name": name})
        return redirect("students:detail", pk=pk)


# --- Import -------------------------------------------------------------------


class ImportStartView(ImportStudents, View):
    def get(self, request):
        importer.clear_expired_imports()
        recent = StudentImport.objects.select_related("uploaded_by")[:10]
        return render(request, "students/import_start.html", {"form": ImportUploadForm(), "recent": recent})

    def post(self, request):
        importer.clear_expired_imports()
        form = ImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                batch = importer.create_preview(uploaded=form.cleaned_data["file"], user=request.user)
            except importer.ImportFileError as exc:
                form.add_error("file", str(exc))
            else:
                return redirect("students:import_preview", pk=batch.pk)
        recent = StudentImport.objects.select_related("uploaded_by")[:10]
        return render(request, "students/import_start.html", {"form": form, "recent": recent})


class ImportTemplateView(ImportStudents, View):
    def get(self, request, fmt):
        if fmt not in ("csv", "xlsx"):
            raise Http404()
        if fmt == "csv":
            response = HttpResponse(importer.template_file("csv"), content_type="text/csv; charset=utf-8")
        else:
            response = HttpResponse(importer.template_file("xlsx"), content_type=XLSX_CONTENT_TYPE)
        response["Content-Disposition"] = f'attachment; filename="student-import-template.{fmt}"'
        return response


def _batch(pk):
    return get_object_or_404(StudentImport, pk=pk)


class ImportPreviewView(ImportStudents, View):
    SHOW = 300

    def get(self, request, pk):
        importer.clear_expired_imports()
        batch = _batch(pk)
        rows = batch.rows
        problems = [r for r in rows if r["errors"]] + [r for r in rows if r["warnings"] and not r["errors"]]
        ok_rows = [r for r in rows if not r["errors"] and not r["warnings"]]
        shown = (problems + ok_rows)[: self.SHOW]
        guardian_keys = {(g["full_name"].lower(), g["phone"]) for r in rows for g in r["clean"]["guardians"]}
        return render(request, "students/import_preview.html", {
            "batch": batch,
            "shown": shown,
            "hidden_count": max(len(rows) - self.SHOW, 0),
            "ok_count": batch.row_count - batch.error_count,
            "guardian_count": len(guardian_keys),
            "expired": batch.state == StudentImport.State.PREVIEW and importer.is_expired(batch),
        })


class ImportConfirmView(ImportStudents, View):
    def post(self, request, pk):
        batch = _batch(pk)
        try:
            count = importer.save_import(request=request, batch=batch)
        except importer.ImportNotAllowed as exc:
            messages.error(request, str(exc))
            return redirect("students:import_preview", pk=pk)
        messages.success(request, _("%(count)s students from %(file)s were saved.") % {"count": count, "file": batch.file_name})
        return redirect("students:list")


class ImportCancelView(ImportStudents, View):
    def post(self, request, pk):
        importer.cancel_import(request=request, batch=_batch(pk))
        messages.info(request, _("Cancelled. Nothing was saved."))
        return redirect("students:import")


class ImportErrorReportView(ImportStudents, View):
    def get(self, request, pk):
        batch = _batch(pk)
        if not batch.rows:
            raise Http404(_("This file's lines are no longer kept."))
        response = HttpResponse(importer.error_report(batch), content_type=XLSX_CONTENT_TYPE)
        base = batch.file_name.rsplit(".", 1)[0][:80] or "import"
        response["Content-Disposition"] = f'attachment; filename="{base}-checked.xlsx"'
        return response


class StudentPrintView(ViewStudents, View):
    """A one-page summary of a student, for printing or saving as PDF."""

    def get(self, request, pk):
        student = get_object_or_404(Student, pk=pk)
        return render(request, "students/print.html", {
            "student": student,
            "links": student.guardian_links.select_related("guardian"),
            "history": student.status_changes.select_related("changed_by"),
            "class_history": student.enrolments.select_related("year", "school_class", "section", "created_by")
                                               .order_by("-year__name", "-created_at"),
            "checklist": checklist_rows(request, student) if request.tenant.can(Perm.DOCUMENTS_VIEW) else None,
        })
