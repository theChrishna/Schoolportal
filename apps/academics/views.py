from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views import View

from apps.core import audit
from apps.core.mixins import InstitutePermissionRequiredMixin
from apps.core.roles import Perm

from . import conversion, promotion, services
from .forms import ClassForm, SectionForm, YearForm
from .models import AcademicYear, SchoolClass, Section


class SetupAcademics(InstitutePermissionRequiredMixin):
    permission_required = Perm.ACADEMICS_SETUP


# --- Academic years -------------------------------------------------------------------------------


class YearListView(SetupAcademics, View):
    def get(self, request):
        return render(request, "academics/years.html", {"years": AcademicYear.objects.order_by("-name")})


class YearEditView(SetupAcademics, View):
    def _page(self, request, form, year):
        return render(request, "form_page.html", {
            "form": form, "back_url": reverse("academics:years"), "submit": _("Save the year"),
            "title": _("Change the year %(name)s") % {"name": year.name} if year.pk else _("Add an academic year"),
            "intro": [_("Write the first and last day as your institute uses them.")],
        })

    def get(self, request, pk=None):
        year = get_object_or_404(AcademicYear, pk=pk) if pk else AcademicYear()
        return self._page(request, YearForm(instance=year), year)

    def post(self, request, pk=None):
        year = get_object_or_404(AcademicYear, pk=pk) if pk else AcademicYear()
        form = YearForm(request.POST, instance=year)
        if form.is_valid():
            saved = form.save()
            audit.record("academic_year_saved", request=request, target=saved, changes={"fields": form.changed_data})
            messages.success(request, _("The year %(name)s was saved.") % {"name": saved.name})
            return redirect("academics:years")
        return self._page(request, form, year)


class YearSetCurrentView(SetupAcademics, View):
    def get(self, request, pk):
        year = get_object_or_404(AcademicYear, pk=pk)
        current = services.current_year()
        return render(request, "confirm.html", {
            "title": _("Make %(name)s the current year?") % {"name": year.name},
            "lines": [_("Class and section on every screen will come from %(name)s.") % {"name": year.name}]
            + ([_("%(old)s will no longer be the current year.") % {"old": current.name}] if current else []),
            "yes_label": _("Yes, make %(name)s the current year") % {"name": year.name},
            "back_url": reverse("academics:years"),
        })

    def post(self, request, pk):
        year = get_object_or_404(AcademicYear, pk=pk)
        try:
            services.set_current(request=request, year=year)
            messages.success(request, _("%(name)s is now the current year.") % {"name": year.name})
        except services.NotAllowed as exc:
            messages.error(request, str(exc))
        return redirect("academics:years")


class YearCloseView(SetupAcademics, View):
    def get(self, request, pk):
        year = get_object_or_404(AcademicYear, pk=pk)
        return render(request, "confirm.html", {
            "title": _("Close the year %(name)s?") % {"name": year.name},
            "lines": [_("Its classes and fees can still be seen, but nothing can be added to it.")],
            "yes_label": _("Yes, close %(name)s") % {"name": year.name}, "danger": True,
            "back_url": reverse("academics:years"),
        })

    def post(self, request, pk):
        year = get_object_or_404(AcademicYear, pk=pk)
        try:
            services.close_year(request=request, year=year)
            messages.success(request, _("%(name)s is closed.") % {"name": year.name})
        except services.NotAllowed as exc:
            messages.error(request, str(exc))
        return redirect("academics:years")


# --- Classes and sections ----------------------------------------------------------------------------


class ClassListView(SetupAcademics, View):
    def get(self, request):
        year = services.current_year()
        classes = SchoolClass.objects.select_related("next_class").annotate(
            students=Count("enrolments", filter=Q(enrolments__year=year, enrolments__ended_at__isnull=True)))
        sections = {}
        for s in Section.objects.all():
            sections.setdefault(s.school_class_id, []).append(s.name)
        return render(request, "academics/classes.html", {"classes": classes, "sections": sections, "year": year})


class ClassEditView(SetupAcademics, View):
    def _page(self, request, form, school_class, section_form=None):
        return render(request, "academics/class_edit.html", {
            "form": form, "school_class": school_class, "section_form": section_form or SectionForm(),
            "sections": school_class.sections.all() if school_class.pk else [],
        })

    def get(self, request, pk=None):
        school_class = get_object_or_404(SchoolClass, pk=pk) if pk else SchoolClass()
        return self._page(request, ClassForm(instance=school_class), school_class)

    def post(self, request, pk=None):
        school_class = get_object_or_404(SchoolClass, pk=pk) if pk else SchoolClass()
        if "section_name" in request.POST and pk:
            section_form = SectionForm({"name": request.POST.get("section_name", "")})
            if section_form.is_valid():
                name = " ".join(section_form.cleaned_data["name"].split())
                if school_class.sections.filter(name__iexact=name).exists():
                    messages.error(request, _("This class already has a section %(name)s.") % {"name": name})
                else:
                    Section.objects.create(school_class=school_class, name=name)
                    audit.record("section_added", request=request, target=school_class, changes={"section": name})
                    messages.success(request, _("Section %(name)s was added.") % {"name": name})
            return redirect("academics:class_edit", pk=pk)
        form = ClassForm(request.POST, instance=school_class)
        if form.is_valid():
            saved = form.save()
            audit.record("class_saved", request=request, target=saved, changes={"fields": form.changed_data})
            messages.success(request, _("The class %(name)s was saved.") % {"name": saved.name})
            return redirect("academics:classes")
        return self._page(request, form, school_class)


# --- Check class names (conversion of the old typed names) ---------------------------------------


class ConvertView(SetupAcademics, View):
    def get(self, request):
        return render(request, "academics/convert.html", {"rows": conversion.old_names(),
                                                          "year": services.current_year()})

    def post(self, request):
        rows = conversion.old_names()
        mapping = {row["text"]: request.POST.get(f"name_{i}", "") for i, row in enumerate(rows)}
        step = request.POST.get("step")
        if step == "edit":
            for i, row in enumerate(rows):
                row["suggested"] = mapping[row["text"]]
            return render(request, "academics/convert.html", {"rows": rows, "year": services.current_year()})
        groups, errors = conversion.check(mapping)
        if step == "save" and not errors:
            try:
                count, classes = conversion.convert(request=request, mapping=mapping)
            except services.NotAllowed as exc:
                messages.error(request, str(exc))
                return redirect("academics:convert")
            messages.success(request, _("%(count)s students now have a class in %(classes)s classes.") % {
                "count": count, "classes": classes})
            return redirect("academics:classes")
        return render(request, "academics/convert_check.html", {
            "groups": groups, "errors": errors, "rows": list(enumerate(rows)), "mapping": mapping,
            "total": sum(g["count"] for g in groups), "year": services.current_year(),
        })


# --- Move students to the next year ----------------------------------------------------------------


def _with_choice(students, choices, default):
    students = list(students)
    for s in students:
        s.choice = choices.get(s.pk, default)
    return students


class PromoteView(InstitutePermissionRequiredMixin, View):
    permission_required = Perm.STUDENTS_PROMOTE

    def _params(self, request, data):
        from_year = services.current_year()
        to_year = AcademicYear.objects.filter(pk=data.get("to_year") or 0).first()
        school_class = SchoolClass.objects.filter(pk=data.get("school_class") or 0).first()
        return from_year, to_year, school_class

    def get(self, request):
        from_year, to_year, school_class = self._params(request, request.GET)
        ctx = {"from_year": from_year, "years": AcademicYear.objects.filter(is_closed=False).exclude(pk=getattr(from_year, "pk", None)),
               "classes": SchoolClass.objects.filter(is_active=True), "to_year": to_year, "school_class": school_class}
        if from_year and to_year and school_class:
            ctx.update(students=_with_choice(promotion.students_of(school_class, from_year, to_year), {},
                                             promotion.default_choice(school_class)), choices=promotion.CHOICES)
        return render(request, "academics/promote.html", ctx)

    def post(self, request):
        from_year, to_year, school_class = self._params(request, request.POST)
        if not (from_year and to_year and school_class):
            return redirect("academics:promote")
        choices = {}
        for key, value in request.POST.items():
            if key.startswith("choice_") and key[7:].isdigit() and value in dict(promotion.CHOICES):
                choices[int(key[7:])] = value
        step = request.POST.get("step")
        summary, errors = promotion.check(school_class=school_class, from_year=from_year, to_year=to_year, choices=choices)
        if step == "save" and not errors:
            try:
                counts = promotion.save(request=request, school_class=school_class, from_year=from_year, to_year=to_year,
                                        choices=choices)
            except Exception as exc:  # e.g. a study-status rule refused one student
                messages.error(request, str(exc))
                return redirect(f"{reverse('academics:promote')}?to_year={to_year.pk}&school_class={school_class.pk}")
            messages.success(request, _("Done for %(class)s: %(up)s moved up, %(repeat)s repeat, %(done)s completed the course, "
                                        "%(left)s left.") % {"class": school_class.name, "up": counts["move_up"],
                                                             "repeat": counts["repeat"], "done": counts["completed"],
                                                             "left": counts["left"]})
            return redirect(f"{reverse('academics:promote')}?to_year={to_year.pk}")
        if step == "edit":
            return render(request, "academics/promote.html", {
                "from_year": from_year, "to_year": to_year, "school_class": school_class,
                "years": AcademicYear.objects.filter(is_closed=False).exclude(pk=from_year.pk),
                "classes": SchoolClass.objects.filter(is_active=True), "choices": promotion.CHOICES,
                "students": _with_choice(summary["students"], choices, promotion.default_choice(school_class))})
        return render(request, "academics/promote_check.html", {
            "summary": summary, "errors": errors, "from_year": from_year, "to_year": to_year,
            "school_class": school_class, "choices": choices,
        })
