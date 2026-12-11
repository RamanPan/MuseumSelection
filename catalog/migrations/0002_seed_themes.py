from django.db import migrations


THEMES = (
    ("history", "История"),
    ("art", "Искусство"),
    ("science", "Наука"),
    ("technology", "Технологии"),
    ("culture", "Культура"),
)


def seed_themes(apps, schema_editor):
    theme = apps.get_model("catalog", "Theme")
    for code, name in THEMES:
        theme.objects.using(schema_editor.connection.alias).get_or_create(
            code=code, defaults={"name": name}
        )


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]
    operations = [migrations.RunPython(seed_themes, migrations.RunPython.noop)]
