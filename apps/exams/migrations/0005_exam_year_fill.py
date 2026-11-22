# Step 2 of 3: link each exam to the AcademicYear with the same name. Years are created by
# name with NO dates: each institute fills them in on Data tools -> Academic years.
from django.db import migrations


def years_from_text(apps, schema_editor):
    Exam = apps.get_model("exams", "Exam")
    AcademicYear = apps.get_model("academics", "AcademicYear")
    for exam in Exam.objects.all():
        year, _new = AcademicYear.objects.get_or_create(group_id=exam.group_id, institute_id=exam.institute_id,
                                                        name=exam.academic_year)
        exam.year_link = year
        exam.save(update_fields=["year_link"])


class Migration(migrations.Migration):
    dependencies = [("exams", "0004_exam_year_link")]
    operations = [migrations.RunPython(years_from_text, migrations.RunPython.noop)]
