import hashlib
from itertools import batched

from django.db import migrations, models


def remove_hh_accounts(apps, schema_editor):
    db = schema_editor.connection.alias
    accounts = apps.get_model("club", "LinkedAccount").objects.using(db).filter(provider="hh")
    members = apps.get_model("club", "Membership").objects.using(db)
    thumbnails = apps.get_model("club", "CachedThumbnail").objects.using(db)

    # The cache shares a table with project covers. Match only keys for these avatars.
    photos = accounts.values_list("member_id", "member__avatar_revision", "details__photo")
    for batch in batched(photos.iterator(chunk_size=256), 256):
        keys = []
        for member_id, revision, photo in batch:
            if isinstance(photo, str) and photo.strip():
                version = hashlib.sha256(f"avatar:{member_id}:{revision}:{photo.strip()[:2048]}".encode()).hexdigest()
                keys.extend((version, hashlib.sha256(f"avatar:512:{version}".encode()).hexdigest()))
        thumbnails.filter(pk__in=keys).delete()

    members.filter(avatar_source="hh").update(avatar_source="auto", avatar_revision=models.F("avatar_revision") + 1)
    accounts.delete()


class Migration(migrations.Migration):
    dependencies = [("club", "0024_optional_profile_skills")]
    operations = [
        migrations.RemoveField(model_name="profile", name="hh_url"),
        migrations.RemoveField(model_name="membership", name="show_hh"),
        migrations.AlterField(
            model_name="linkedaccount", name="provider",
            field=models.CharField(max_length=10, choices=[("github", "GitHub"), ("telegram", "Telegram")]),
        ),
        migrations.AlterField(
            model_name="membership", name="avatar_source",
            field=models.CharField("Источник фото", max_length=10, default="auto", choices=[
                ("auto", "Автоматически"), ("upload", "Своё фото"), ("initials", "Инициалы"),
                ("github", "GitHub"), ("telegram", "Telegram"),
            ]),
        ),
        # Finish DDL before the updates queue deferred foreign-key checks on PostgreSQL.
        # Reversing the schema recreates empty fields. Their original values require a backup.
        migrations.RunPython(remove_hh_accounts, migrations.RunPython.noop),
    ]
