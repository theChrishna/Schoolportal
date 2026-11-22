# Step 3 of 3: the year text is replaced by the link, and the "one per year" rule is back.
from django.db import migrations, models
from django.db.models import Q
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("scholarships", "0006_application_year_fill")]
    operations = [
        migrations.RemoveField(model_name="application", name="academic_year"),
        migrations.RenameField(model_name="application", old_name="year_link", new_name="academic_year"),
        migrations.AlterField(model_name="application", name="academic_year", field=models.ForeignKey(
            on_delete=django.db.models.deletion.PROTECT, related_name="scholarship_applications",
            to="academics.academicyear", verbose_name="academic year")),
        migrations.AlterModelOptions(name="application", options={"ordering": ["-academic_year__name", "student__full_name"]}),
        migrations.AddConstraint(model_name="application", constraint=models.UniqueConstraint(
            condition=~Q(status="cancelled"), fields=("student", "scheme", "academic_year"),
            name="scholarships_one_application_per_year",
            violation_error_message="This student already has an application for this scheme and year.")),
    ]
