from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import Count
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.text import slugify

from .models import Contribution, Membership, Profile, Project, VerifiedEmail


class DemoRosterTests(TestCase):
    @override_settings(DEMO_MODE=False)
    def test_seed_requires_the_demo_database(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo", stdout=StringIO())
        self.assertFalse(Profile.objects.exists())

    @override_settings(DEMO_MODE=True)
    def test_roster_survives_reseeding_and_is_visible_in_the_club(self):
        call_command("seed_demo", stdout=StringIO())
        roster = Profile.objects.filter(member__user__username__startswith="demo-roster-")
        counts = roster.order_by().values("study_group").annotate(total=Count("pk"))
        self.assertEqual({row["study_group"]: row["total"] for row in counts}, {
            "М8О-101БВ-26": 27, "М8О-102БВ-26": 25, "М8О-103БВ-26": 27,
            "М8О-104БВ-26": 28, "М8О-105БВ-26": 27, "М8О-106БВ-26": 24,
        })
        for name in roster.values_list("name", flat=True):
            self.assertRegex(name, r"^[А-Яа-яЁё]{2,}(?:[ -][А-Яа-яЁё]{2,})+$")
        self.assertEqual(Profile.objects.count(), 163)
        self.assertFalse(VerifiedEmail.objects.filter(member__profile__in=roster).exists())
        self.assertFalse(roster.annotate(n=Count("skills")).filter(n__lt=3).exists())
        self.assertEqual(Contribution.objects.filter(profile__in=roster, project__repository_url="").order_by().values("text").distinct().count(), 158)

        totals = [0, 0, 0]
        all_same = all_different = False
        for project in Project.objects.filter(repository_url="").select_related("owner"):
            groups = list(project.contributions.values_list("profile__study_group", flat=True))
            same = groups.count(project.owner.study_group)
            second = project.contributions.filter(profile__study_year=2).count()
            totals[0] += same
            totals[1] += len(groups) - same - second
            totals[2] += second
            all_same |= same == len(groups)
            all_different |= len(set(groups)) == len(groups)
        self.assertEqual(totals, [106, 52, 18])
        self.assertTrue(all_same and all_different)
        imported = Project.objects.exclude(repository_url="")
        self.assertEqual(imported.count(), 6)
        self.assertEqual(Contribution.objects.filter(project__in=imported).count(), 13)
        self.assertEqual(imported.get(title="Red Wings Network Strategy").contributions.count(), 5)

        profile = roster.get(name="Кирилл Зотов")
        credit = profile.contributions.get()
        self.client.force_login(get_user_model().objects.get(username="demo-misha"))
        for route in ("home", "directory"):
            matches = self.client.get(reverse(route), {"group": profile.study_group}, HTTP_X_REQUESTED_WITH="XMLHttpRequest").context["matches"]
            self.assertEqual({row["person"].pk for row in matches}, set(roster.filter(study_group=profile.study_group).values_list("pk", flat=True)))
        page = self.client.get(reverse("person", args=[profile.pk]))
        for text in (profile.name, profile.desired_role, credit.text, credit.project.title, "Демопрофиль"):
            self.assertContains(page, text)

        credit.text = "Отредактированная учебная история."
        credit.save()
        call_command("seed_demo", stdout=StringIO())
        credit.refresh_from_db()
        self.assertEqual(credit.text, "Отредактированная учебная история.")
        self.assertEqual(roster.count(), 158)
        self.assertEqual(Project.objects.filter(owner__in=roster).count(), 36)
        self.assertEqual(Contribution.objects.filter(profile__in=roster).count(), 171)

    @override_settings(DEMO_MODE=True)
    def test_existing_demo_groups_and_retired_placeholders(self):
        users = get_user_model().objects
        member = Membership.objects.create(user=users.create_user("viewer"), is_active=True)
        viewer = Profile.objects.create(member=member, name="Миша Волков", study_group="М8О-105Б-26")
        for name in ("В А", "Petrov Ivan"):
            username = "demo-roster-" + slugify(f"М8О-101Б-26-{name}", allow_unicode=True)
            sample = Membership.objects.create(user=users.create_user(username), is_active=True)
            Profile.objects.create(member=sample, name=name, study_group="М8О-101Б-26")
        for username, name, old_group in [
            ("demo-misha", "Миша Волков", "М8О-203БВ-25"),
            ("demo-star-4", "Аня Лисова", "М8О-102БВ-26"),
        ]:
            sample = Membership.objects.create(user=users.create_user(username), is_active=True)
            Profile.objects.create(member=sample, name=name, study_group=old_group)
        call_command("seed_demo", stdout=StringIO())
        viewer.refresh_from_db()
        self.assertEqual(viewer.study_group, "М8О-105Б-26")
        self.assertFalse(Profile.objects.filter(name__in=["В А", "Petrov Ivan"], member__is_active=True).exists())
        self.assertFalse(Profile.objects.filter(member__user__username="demo-star-4").exists())
        self.client.force_login(users.get(username="demo-misha"))
        misha = Profile.objects.get(member__user__username="demo-misha")
        self.assertEqual((misha.study_group, misha.study_year, misha.is_graduate), ("М8О-103БВ-26", 1, False))
        page = self.client.get(reverse("home"))
        self.assertContains(page, 'id="self-pointer"')
        self.assertNotContains(page, "Добавить свою звезду")
        self.assertEqual([star["id"] for star in page.context["sky"]["people"] if star["self"]], [misha.pk])
        self.assertEqual(self.client.get(reverse("projects:index")).status_code, 200)
