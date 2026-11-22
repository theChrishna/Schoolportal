# Written by hand: the class and section text is RENAMED (kept), not dropped, so the head
# can convert it on "Check class names". A student's class now comes from their Enrolment.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0002_alter_institute_code_alter_membership_role_and_more"),
        ("students", "0002_alter_guardian_address_alter_guardian_alt_phone_and_more"),
    ]

    operations = [
        migrations.RemoveIndex(model_name="student", name="students_status_class"),
        migrations.RenameField(model_name="student", old_name="class_name", new_name="old_class_text"),
        migrations.RenameField(model_name="student", old_name="section", new_name="old_section_text"),
        migrations.AlterField(model_name="student", name="old_class_text",
                              field=models.CharField(blank=True, editable=False, max_length=50)),
        migrations.AlterField(model_name="student", name="old_section_text",
                              field=models.CharField(blank=True, editable=False, max_length=20)),
        migrations.AddIndex(model_name="student",
                            index=models.Index(fields=["institute", "status"], name="students_status")),
    ]
