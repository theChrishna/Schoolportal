# Step 3 of 3: the year text is replaced by the link; typed class names are kept as
# old_class_names until the head links them to classes on "Check class names".
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("exams", "0005_exam_year_fill")]
    operations = [
        migrations.RemoveField(model_name="exam", name="academic_year"),
        migrations.RenameField(model_name="exam", old_name="year_link", new_name="academic_year"),
        migrations.AlterField(model_name="exam", name="academic_year", field=models.ForeignKey(
            on_delete=django.db.models.deletion.PROTECT, related_name="exams", to="academics.academicyear",
            verbose_name="academic year")),
        migrations.RenameField(model_name="exam", old_name="class_names", new_name="old_class_names"),
        migrations.AlterField(model_name="exam", name="old_class_names",
                              field=models.JSONField(blank=True, default=list, editable=False)),
        migrations.AddField(model_name="exam", name="classes", field=models.ManyToManyField(
            blank=True, related_name="exams", to="academics.schoolclass", verbose_name="classes that sit this exam")),
        migrations.AlterModelOptions(name="examattendance", options={"ordering": ["student__full_name"]}),
    ]
