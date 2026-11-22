"""
"Check class names": turn the old typed class and section text into real classes,
sections and current-year enrolments.

1. old_names() lists every distinct old class text with its number of students.
2. The head gives each one the class name it should become. Giving two spellings the same
   name merges them ("BA Year 1" and "B.A. Year 1" -> "BA Year 1").
3. check() shows what will be created. Nothing is saved before convert().
"""

import re
from collections import OrderedDict

from django.db import transaction
from django.utils.translation import gettext as _

from apps.core import audit
from apps.exams.models import Exam
from apps.students.models import Student
from apps.students.status import StudentStatus

from .models import Enrolment, SchoolClass, Section
from .services import NotAllowed, enrol, require_current_year


def _clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def waiting_students():
    """Students with old class text and no class yet in any year."""
    return (Student.objects.exclude(status=StudentStatus.ENTERED_IN_ERROR).exclude(old_class_text="")
            .filter(enrolments__isnull=True))


def old_names():
    rows = OrderedDict()
    for text, section in waiting_students().order_by("old_class_text").values_list("old_class_text", "old_section_text"):
        row = rows.setdefault(text, {"text": text, "count": 0, "sections": set(), "suggested": _clean(text)})
        row["count"] += 1
        if _clean(section):
            row["sections"].add(_clean(section))
    for row in rows.values():
        row["sections"] = sorted(row["sections"])
    return list(rows.values())


def check(mapping):
    """
    mapping: {old text: new class name}. Returns (groups, errors) where groups is a list of
    {"name", "exists", "texts": [(text, count)], "sections": [...], "count"}.
    """
    errors = []
    existing = {c.name.lower(): c for c in SchoolClass.objects.all()}
    groups = OrderedDict()
    for row in old_names():
        name = _clean(mapping.get(row["text"], ""))
        if not name:
            errors.append(_("Write the class name for “%(text)s”.") % {"text": row["text"]})
            continue
        if len(name) > 50:
            errors.append(_("The class name “%(name)s” is too long (at most 50 letters).") % {"name": name})
            continue
        key = name.lower()
        g = groups.setdefault(key, {"name": existing[key].name if key in existing else name, "exists": key in existing,
                                    "texts": [], "sections": set(), "count": 0})
        g["texts"].append((row["text"], row["count"]))
        g["sections"].update(row["sections"])
        g["count"] += row["count"]
    for g in groups.values():
        g["sections"] = sorted(g["sections"])
        g["merged"] = len(g["texts"]) > 1
    return list(groups.values()), errors


@transaction.atomic
def convert(*, request, mapping):
    year = require_current_year()
    if not year.dates_set:
        raise NotAllowed(_("Fill in the first and last day of %(year)s first.") % {"year": year.name})
    groups, errors = check(mapping)
    if errors:
        raise NotAllowed(errors[0])
    classes = {}
    position = (SchoolClass.objects.order_by("-position").values_list("position", flat=True).first() or 0) + 10
    for g in groups:
        school_class = SchoolClass.objects.filter(name__iexact=g["name"]).first()
        if school_class is None:
            school_class = SchoolClass.objects.create(name=g["name"], position=position)
            position += 10
        for text, _count in g["texts"]:
            classes[text] = school_class
    count = 0
    ids = list(waiting_students().values_list("pk", flat=True))
    for student in Student.objects.filter(pk__in=ids).select_for_update().order_by("pk"):
        school_class = classes.get(student.old_class_text)
        if school_class is None:
            continue
        section = None
        if _clean(student.old_section_text):
            section, _new = Section.objects.get_or_create(school_class=school_class, name=_clean(student.old_section_text))
        enrol(student=student, year=year, school_class=school_class, section=section,
              how=Enrolment.How.CONVERTED, user=request.user)
        count += 1
    linked = 0
    for exam in Exam.objects.exclude(old_class_names=[]):
        for text in exam.old_class_names:
            target = classes.get(text) or SchoolClass.objects.filter(name__iexact=_clean(mapping.get(text, text))).first()
            if target:
                exam.classes.add(target)
                linked += 1
    audit.record("classes_converted", request=request, changes={
        "year": year.name, "students": count, "classes": len(groups),
        "merged": [g["name"] for g in groups if g["merged"]], "exam_links": linked})
    return count, len(groups)
