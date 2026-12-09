import hashlib
import unittest

from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from .models import CachedThumbnail, LinkedAccount, Membership, Profile, UploadedAvatar


class RemoveHhMigrationTests(unittest.TestCase):
    databases = {"default"}

    def test_existing_links_avatars_and_profile_content(self):
        # Roll back the entire fixture, including the schema changes, after exercising both versions.
        with connection.constraint_checks_disabled(), transaction.atomic():
            old = MigrationExecutor(connection).migrate([("club", "0024_optional_profile_skills")]).apps
            members = old.get_model("club", "Membership").objects
            links = old.get_model("club", "LinkedAccount").objects
            photos = old.get_model("club", "CachedThumbnail").objects
            user_model = old.get_model("auth", "User")
            pinned = members.create(user=user_model.objects.create(username="pinned"), avatar_source="hh", show_hh=False)
            auto = members.create(user=user_model.objects.create(username="auto"), avatar_source="auto")
            upload = members.create(user=user_model.objects.create(username="upload"), avatar_source="upload")
            old.get_model("club", "UploadedAvatar").objects.create(member=upload, image=b"own image")
            profile = old.get_model("club", "Profile").objects.create(
                member=pinned, name="Сохранённое имя", desired_role="Аналитик", opportunity="job", study_group="М8О-103БВ-26",
                hh_url="https://hh.ru/resume/manual", github_url="https://github.com/manual",
            )
            skill = old.get_model("club", "Skill").objects.create(slug="migration-skill", name="Навык")
            profile.skills.add(skill)
            past = profile.jobs.create(organization="Сбербанк / МАИ", role="Стажёр", start="2025-01-01", end="2025-06-01")
            current = profile.jobs.create(organization="СБЕРБАНК", role="Аналитик", start="2025-07-01")
            legacy_photo = "https://hhcdn.ru/photo.jpg"
            for member in (pinned, auto, upload):
                links.create(member=member, provider="hh", external_id=str(member.pk), url="https://hh.ru/resume/linked",
                             details={"photo": legacy_photo, "name": "Имя из резюме", "skills": ["Другой навык"]})
            github_photo = "https://avatars.githubusercontent.com/u/42"
            github = links.create(member=auto, provider="github", external_id="42", details={"photo": github_photo})
            telegram = links.create(member=upload, provider="telegram", external_id="43", url="https://t.me/student")
            small = hashlib.sha256(f"avatar:{pinned.pk}:0:{legacy_photo}".encode()).hexdigest()
            large = hashlib.sha256(f"avatar:512:{small}".encode()).hexdigest()
            for key in (small, large, "unrelated-cache"):
                photos.create(pk=key, image=b"cached")

            connection.check_constraints()
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())

            self.assertFalse(LinkedAccount.objects.filter(provider="hh").exists())
            self.assertEqual(LinkedAccount.objects.get(pk=github.pk).details, {"photo": github_photo})
            self.assertEqual(LinkedAccount.objects.get(pk=telegram.pk).url, telegram.url)
            self.assertFalse(CachedThumbnail.objects.filter(pk__in=[small, large]).exists())
            self.assertTrue(CachedThumbnail.objects.filter(pk="unrelated-cache").exists())
            saved = Profile.objects.get(pk=profile.pk)
            self.assertEqual((saved.name, saved.desired_role, saved.github_url),
                             (profile.name, profile.desired_role, profile.github_url))
            self.assertEqual(list(saved.skills.values_list("pk", flat=True)), [skill.pk])
            self.assertEqual(saved.seeking_labels, ["Ищу работу"])
            now, history = saved.jobs.all()
            self.assertEqual((now.pk, now.organization, now.company_name, now.is_primary), (current.pk, "СБЕРБАНК", "Сбер", True))
            self.assertEqual((history.pk, history.company_name, history.is_current, str(history.end)),
                             (past.pk, "Сбербанк / МАИ", False, "2025-06-01"))
            self.assertEqual((saved.member.avatar_source, saved.member.avatar_url), ("auto", ""))
            self.assertEqual(Membership.objects.get(pk=auto.pk).avatar_url, github_photo)
            self.assertEqual(Membership.objects.get(pk=upload.pk).avatar_source, "upload")
            self.assertEqual(bytes(UploadedAvatar.objects.get(pk=upload.pk).image), b"own image")
            with connection.cursor() as cursor:
                for table, field in (("club_profile", "hh_url"), ("club_membership", "show_hh")):
                    columns = connection.introspection.get_table_description(cursor, table)
                    self.assertNotIn(field, [column.name for column in columns])
            transaction.set_rollback(True)
