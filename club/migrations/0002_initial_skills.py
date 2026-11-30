from django.db import migrations


def add_skills(apps, schema_editor):
    skill = apps.get_model("club", "Skill")
    for slug, label in [
        ("backend", "Бэкенд"), ("frontend", "Фронтенд"), ("python", "Python"),
        ("ml", "ML"), ("design", "Дизайн"), ("electronics", "Электроника"),
    ]:
        skill.objects.using(schema_editor.connection.alias).get_or_create(slug=slug, defaults={"name": label})


class Migration(migrations.Migration):
    dependencies = [("club", "0001_initial")]
    operations = [migrations.RunPython(add_skills, migrations.RunPython.noop)]
