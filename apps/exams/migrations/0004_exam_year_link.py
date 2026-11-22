# Step 1 of 3 (each step is its own transaction): add an empty link to an AcademicYear.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("academics", "0001_initial"), ("exams", "0003_attendanceentry_kind_attendanceentry_sheet_name")]
    operations = [
        migrations.AddField(model_name="exam", name="year_link", field=models.ForeignKey(
            null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="academics.academicyear")),
    ]
