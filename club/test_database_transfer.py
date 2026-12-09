import hashlib
import json
import tempfile
import unittest
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from projects.models import ProjectCover
from .email_codes import code_digest, consume, deliver_next, delivery_code
from .groups import cohort, study_course
from .management.commands import import_sqlite
from .models import CachedThumbnail, EmailCode, MailDelivery, Membership, Profile, Project, Skill, UploadedAvatar, VerifiedEmail


class DatabaseFunctionTests(TestCase):
    def test_unicode_and_legacy_cohorts_match_python(self):
        with connection.cursor() as cur:
            for label in [" ЁЖ Straße ", "М8О–203БВ–25", "  M8O-103БВ-26 ", "Курс 3, 2-й курс", "Выпуск", ""]:
                cur.execute("SELECT club_casefold(%s)", [label])
                self.assertEqual(cur.fetchone()[0], label.casefold())
                for course, graduate, year in [(None, False, None), (6, False, None), (None, True, 2026)]:
                    cur.execute("SELECT club_study_course(%s,%s), club_map_cohort(%s,%s,%s,%s)",
                                [label, course, label, course, graduate, year])
                    self.assertEqual(cur.fetchone(), (study_course(label, course), cohort(label, course, graduate, year)))


@unittest.skipUnless(connection.vendor == "postgresql", "SQLite to PostgreSQL integration")
class ImportTests(unittest.TestCase):
    databases = {"default"}

    def test_snapshot_identity_atomicity_bytes_permissions_and_sequences(self):
        self.check_snapshot(legacy=False)

    def test_import_pre_lease_snapshot(self):
        self.check_snapshot(legacy=True)

    @override_settings(DEMO_MODE=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def check_snapshot(self, legacy):
        sink = StringIO()
        with tempfile.TemporaryDirectory() as folder, transaction.atomic():
            path = Path(folder) / "frozen.sqlite3"
            user_model = get_user_model()
            with import_sqlite.sqlite_connection("fixture", path):
                call_command("migrate", database="fixture", verbosity=0, interactive=False, skip_checks=True)
                user = user_model.objects.using("fixture").create(username="transfer")
                perm = Permission.objects.using("fixture").get(codename="add_profile")
                user.user_permissions.add(perm)
                member = Membership.objects.using("fixture").create(user=user, is_active=True)
                profile = Profile.objects.using("fixture").create(member=member, name="Тест", study_group="М8О-103БВ-26")
                project = Project.objects.using("fixture").create(owner=profile, title="Перенос")
                buffer = BytesIO()
                Image.new("RGB", (12, 12), "navy").save(buffer, "WEBP")
                photo = buffer.getvalue()
                UploadedAvatar.objects.using("fixture").create(member=member, image=photo)
                ProjectCover.objects.using("fixture").create(project=project, image=photo, digest=hashlib.sha256(photo).hexdigest())
                CachedThumbnail.objects.using("fixture").create(pk="old-cache", image=photo)
                address = "transfer@mai.education"
                VerifiedEmail.objects.using("fixture").create(member=member, address=address, kind="mai")
                code = EmailCode(member=member, address=address, purpose="login")
                otp = delivery_code(code)
                code.digest = code_digest(code, otp)
                code.save(using="fixture")
                MailDelivery.objects.using("fixture").create(challenge=code, available_at=timezone.now())
                retired = user_model.objects.using("fixture").create(id=7331, username="retired")
                retired.delete(using="fixture")
                if legacy:
                    call_command("migrate", "club", "0020", database="fixture", verbosity=0, interactive=False, skip_checks=True)
                    member.linked_accounts.using("fixture").create(member_id=member.pk, provider="hh", external_id="legacy")
                    Membership.objects.using("fixture").filter(pk=member.pk).update(avatar_source="hh")
            with path.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            path.with_suffix(".sqlite3.json").write_text(json.dumps({
                "instance": "demo", "engine": "sqlite", "sha256": digest,
            }), encoding="utf-8")

            def load():
                call_command("import_sqlite", path, instance="demo", stdout=sink)

            with connection.cursor() as cur:
                cur.execute("SET LOCAL maikoresha.instance TO 'main'")
                with self.assertRaises(CommandError):
                    load()
                cur.execute("SET LOCAL maikoresha.instance TO 'demo'")
            guard = user_model.objects.create(username="existing")
            with self.assertRaises(CommandError):
                load()
            guard.delete()
            initial_skills = list(Skill.objects.values_list())
            transfer = import_sqlite.transfer_table

            def fault(model, src, dst):
                count = transfer(model, src, dst)
                if model is Project:
                    raise CommandError("Simulated interruption")
                return count

            with patch.object(import_sqlite, "transfer_table", fault), self.assertRaises(CommandError):
                load()
            self.assertFalse(user_model.objects.exists())
            self.assertEqual(list(Skill.objects.values_list()), initial_skills)
            load()
            if legacy:
                member.refresh_from_db(using="default")
                self.assertEqual(member.avatar_source, "auto")
                self.assertFalse(member.linked_accounts.filter(provider="hh").exists())
                with path.open("rb") as handle:
                    self.assertEqual(hashlib.file_digest(handle, "sha256").hexdigest(), digest)
            self.assertEqual(bytes(UploadedAvatar.objects.get(pk=member.pk).image), photo)
            self.assertEqual(bytes(ProjectCover.objects.get(pk=project.pk).image), photo)
            cached = CachedThumbnail.objects.get(pk="old-cache")
            self.assertEqual(bytes(cached.image), photo)
            self.assertFalse(cached.loading)
            self.assertTrue(user_model.objects.get(pk=user.pk).user_permissions.filter(pk=perm.pk).exists())
            self.assertEqual(MailDelivery.objects.get().challenge.created, code.created)
            self.assertTrue(deliver_next())
            self.assertFalse(deliver_next())
            self.assertIn(otp, mail.outbox[-1].body)
            self.assertEqual(consume(code.pk, "login", otp).pk, user.pk)
            self.assertIsNone(consume(code.pk, "login", otp))
            self.assertGreater(user_model.objects.create(username="new").pk, 7331)
            with self.assertRaises(CommandError):
                load()
            transaction.set_rollback(True)
