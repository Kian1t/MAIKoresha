from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Contribution, Membership, Profile, Project


class MapConnectionTests(TestCase):
    @classmethod
    def person(cls, name, group="", **fields):
        user = get_user_model().objects.create_user(name)
        member = Membership.objects.create(user=user, is_active=True)
        return Profile.objects.create(member=member, name=name, study_group=group, **fields)

    @classmethod
    def team(cls, owner, title, *people):
        project = Project.objects.create(owner=owner, title=title)
        for person in people:
            Contribution.objects.create(project=project, profile=person)
        return project

    @classmethod
    def setUpTestData(cls):
        cls.me = cls.person("Я", "М8О-103БВ-26")
        cls.peer = cls.person("Одногруппник", cls.me.study_group)
        cls.author = cls.person("Автор", "М8О-201БВ-25")
        cls.bridge = cls.person("Его одногруппница", cls.author.study_group)
        cls.alum = cls.person("Выпускница", is_graduate=True, graduation_year=2026)
        cls.far = cls.person("Четвёртый шаг")
        cls.first = cls.team(cls.author, "Атлас", cls.me)
        cls.team(cls.alum, "Орбита", cls.bridge)
        cls.team(cls.far, "Маяк", cls.alum)

    def setUp(self):
        self.client.force_login(self.me.member.user)

    def graph(self, **params):
        return self.client.get(reverse("map_connections"), params).json()

    def test_exact_circles_and_mixed_path(self):
        direct = self.graph()
        self.assertCountEqual(direct["members"], [self.peer.pk, self.author.pk])
        self.assertEqual(direct["project_neighbors"], [self.author.pk])
        self.assertEqual(self.graph(distance=2)["members"], [self.bridge.pk])
        self.assertEqual(self.graph(distance=3)["members"], [self.alum.pk])
        data = self.graph(target=self.alum.pk, distance=1)
        self.assertEqual([p["id"] for p in data["people"]], [self.me.pk, self.author.pk, self.bridge.pk, self.alum.pk])
        self.assertEqual(data["people"][-1]["region"], "alumni:2026")
        self.assertEqual(data["people"][1]["url"], reverse("person", args=[self.author.pk]))
        self.assertEqual(data["steps"][0]["projects"], [
            {"title": self.first.title, "url": reverse("projects:detail", args=[self.first.pk])}])
        self.assertEqual(data["steps"][1], {"source": self.author.pk, "target": self.bridge.pk,
                         "projects": [], "group": self.author.study_group})
        self.assertEqual(self.graph(target=self.far.pk)["steps"], [])
        self.assertEqual(self.graph(type="projects", target=self.bridge.pk)["steps"], [])
        self.assertEqual(self.graph(type="groups", distance=2)["members"], [])

    def test_shortest_first_then_most_project_steps_and_both_reasons(self):
        # The lower-id peer offers a group + project path. Both project steps win.
        self.team(self.peer, "Лаборатория", self.bridge)
        second = self.team(self.bridge, "Компас", self.author)
        steps = self.graph(target=self.bridge.pk)["steps"]
        self.assertEqual([s["target"] for s in steps], [self.author.pk, self.bridge.pk])
        self.assertEqual((steps[-1]["group"], steps[-1]["projects"][0]["title"]),
                         (self.author.study_group, second.title))
        self.bridge.study_group = self.me.study_group
        self.bridge.save()
        self.assertEqual([s["group"] for s in self.graph(target=self.bridge.pk)["steps"]], [self.me.study_group])
        self.assertEqual(len(self.graph(type="projects", target=self.bridge.pk)["steps"]), 2)
        self.team(self.me, "Второй проект", self.author, self.me)
        self.assertEqual(len(self.graph(target=self.author.pk)["steps"][0]["projects"]), 2)

    def test_unpublished_nodes_projects_and_incomplete_groups(self):
        hidden = self.person("Скрытый", self.me.study_group)
        hidden.member.user.is_active = False
        hidden.member.user.save()
        self.team(hidden, "Скрытый проект", self.far, self.me)
        self.assertNotIn(hidden.pk, self.graph()["members"])
        self.assertEqual(self.client.get(reverse("map_connections"), {"target": hidden.pk}).status_code, 404)
        self.assertEqual(self.graph(target=self.far.pk)["steps"], [])
        self.author.member.is_active = False
        self.author.member.save()
        self.assertEqual(self.graph(target=self.bridge.pk)["steps"], [])
        for code in ("", "1 курс", "103"):
            Profile.objects.filter(pk__in=[self.me.pk, self.peer.pk]).update(study_group=code)
            self.assertEqual(self.graph(type="groups")["members"], [])

    def test_access_and_parameters(self):
        self.assertEqual(self.client.get(reverse("map_connections"), {"distance": 4}).status_code, 400)
        self.assertEqual(self.client.get(reverse("map_connections"), {"type": "skills"}).status_code, 400)
        self.client.force_login(self.person("Читатель").member.user)
        Profile.objects.filter(name="Читатель").delete()
        self.assertEqual(self.graph(), {"needs_profile": True})
        self.client.logout()
        self.assertEqual(self.client.get(reverse("map_connections")).status_code, 302)
