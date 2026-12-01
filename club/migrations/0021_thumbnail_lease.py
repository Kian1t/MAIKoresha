from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0020_postgresql")]
    operations = [
        migrations.AddField(
            model_name="cachedthumbnail", name="loading",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
