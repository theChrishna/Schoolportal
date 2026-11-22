# Step 2 of 3: link each application to the AcademicYear with the same name (created with no dates).
from django.db import migrations


def years_from_text(apps, schema_editor):
    Application = apps.get_model("scholarships", "Application")
    AcademicYear = apps.get_model("academics", "AcademicYear")
    for app in Application.objects.all():
        year, _new = AcademicYear.objects.get_or_create(group_id=app.group_id, institute_id=app.institute_id,
                                                        name=app.academic_year)
        app.year_link = year
        app.save(update_fields=["year_link"])


class Migration(migrations.Migration):
    dependencies = [("scholarships", "0005_application_year_link")]
    operations = [migrations.RunPython(years_from_text, migrations.RunPython.noop)]
