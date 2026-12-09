from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [("club", "0025_remove_hh")]

    operations = [
        migrations.AddField(
            model_name="project",
            name="created_at",
            field=models.DateTimeField(null=True, editable=False),
        ),
        migrations.AlterField(
            model_name="project",
            name="created_at",
            field=models.DateTimeField(default=timezone.now, null=True, editable=False),
        ),
    ]
