from django.db import migrations


def allow_several(apps, schema_editor):
    # One signed undertaking per scholarship and year, so a student can have several.
    DocumentType = apps.get_model("documents", "DocumentType")
    DocumentType.objects.filter(code="UNDERTAKING").update(allow_multiple=True)


class Migration(migrations.Migration):
    dependencies = [
        ("scholarships", "0001_initial"),
        ("documents", "0003_alter_bulkupload_state_and_more"),
    ]

    operations = [migrations.RunPython(allow_several, migrations.RunPython.noop)]
