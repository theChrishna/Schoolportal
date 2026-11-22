# Step 1 of 3: add an empty link to an AcademicYear (the old unique rule is re-added in step 3).
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("academics", "0001_initial"), ("exams", "0006_exam_year_and_classes"),
                    ("scholarships", "0004_examcondition_marked_absent_by_hand")]
    operations = [
        migrations.RemoveConstraint(model_name="application", name="scholarships_one_application_per_year"),
        migrations.AddField(model_name="application", name="year_link", field=models.ForeignKey(
            null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="academics.academicyear")),
    ]
