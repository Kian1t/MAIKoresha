from io import BytesIO, StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from club.demo_portfolio import ARCHIVE, COURSE, EXAMPLE, GRADUATE, REPOSITORY, STUDENT
from club.models import LinkedAccount, Profile, Project


class GraduatePortfolioTests(TestCase):
    @override_settings(DEMO_MODE=False)
    def test_seed_refuses_main(self):
        with self.assertRaises(CommandError):
            call_command("seed_graduate_portfolio")
        self.assertFalse(Profile.objects.exists())

    @override_settings(DEMO_MODE=True)
    def test_alumni_portfolio_and_connections_as_student_and_as_viewer(self):
        call_command("seed_demo", stdout=StringIO())
        for _ in range(2):
            call_command("seed_graduate_portfolio", stdout=StringIO())
        graduate = Profile.objects.get(member__user__username=GRADUATE)
        student = Profile.objects.get(member__user__username=STUDENT)
        viewer = Profile.objects.get(member__user__username="demo-misha")
        course = Project.objects.get(owner=graduate, title=COURSE)
        archive = Project.objects.get(owner=graduate, title=ARCHIVE)
        example = Project.objects.get(owner=student, title=EXAMPLE)
        self.assertEqual(set(example.contributions.values_list("profile_id", flat=True)), {student.pk, graduate.pk})
        self.assertFalse(LinkedAccount.objects.filter(member=graduate.member).exists())
        self.client.force_login(student.member.user)
        alumni = self.client.get(reverse("star_page"), {"region": "alumni:"}).json()["people"]
        star = next(p for p in alumni if p["id"] == graduate.pk)
        page = self.client.get(star["url"])
        for value in (COURSE, ARCHIVE, "companies/tbank.png", "SRE Lead", "Яндексе", "МАИ · бакалавриат",
                      "ВШЭ · магистратура", "https://github.com/Maxsmile123", "https://t.me/MASysoev"):
            self.assertContains(page, value)
        self.assertEqual(self.client.get(star["avatar"])["Content-Type"], "image/webp")
        for project, shortcut in ((course, "course"), (archive, "archive")):
            path = reverse("projects:detail", args=[project.pk])
            self.assertContains(page, path)
            self.assertContains(self.client.get(reverse("projects:index")), path)
            sheet = self.client.get(reverse("graduate_showcase", args=[shortcut]), follow=True)
            self.assertContains(sheet, "Демо · по открытым данным")
            self.assertContains(sheet, "Архив · 2020" if project == archive else REPOSITORY)
        with Image.open(BytesIO(self.client.get(course.cover_url).content)) as cover:
            self.assertEqual(cover.size, (640, 320))
        params = {"mode": "to", "type": "projects", "lens": "connections", "distance": "1", "person": graduate.pk}
        for actor in (student, viewer):
            self.client.force_login(actor.member.user)
            if actor == viewer:
                self.assertFalse(self.client.get(reverse("map_connections"), params).json()["routes"])
                params["example"] = "savva-maxim"
            graph = self.client.get(reverse("map_connections"), params).json()
            self.assertEqual(graph["routes"][0]["total"], 1)
            edge, = graph["steps"].values()
            self.assertEqual((edge["source"], edge["target"], edge["cost"]), (student.pk, graduate.pk, 1))
            self.assertEqual(edge["projects"], [{"title": EXAMPLE, "url": reverse("projects:detail", args=[example.pk])}])
        map_page = self.client.get(reverse("graduate_showcase", args=["map"]), follow=True)
        self.assertContains(map_page, f'data-origin="{student.pk}"')
