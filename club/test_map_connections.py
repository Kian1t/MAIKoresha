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
        cls.author = cls.person("Лера", "М8О-201БВ-25")
        cls.bridge = cls.person("Миша", cls.author.study_group)
        cls.alum = cls.person("Выпускница", is_graduate=True, graduation_year=2026)
        cls.far = cls.person("Дальний участник")
        cls.first = cls.team(cls.author, "Атлас", cls.me)
        cls.team(cls.alum, "Орбита", cls.bridge)
        cls.team(cls.far, "Маяк", cls.alum)

    def setUp(self):
        self.client.force_login(self.me.member.user)

    def graph(self, **params):
        return self.client.get(reverse("map_connections"), params).json()

    def targets(self, data):
        return [route["target"] for route in data["routes"]]

    def test_exact_cost_circles_include_complete_chains(self):
        two_projects = self.person("Два проекта")
        self.team(self.author, "Компас", two_projects)
        self.assertEqual(self.targets(self.graph()), [self.author.pk])
        data = self.graph(distance=2)
        self.assertCountEqual(self.targets(data), [self.peer.pk, two_projects.pk])
        paths = {route["target"]: route for route in data["routes"]}
        self.assertEqual(paths[self.peer.pk]["people"], [self.me.pk, self.peer.pk])
        self.assertEqual(paths[two_projects.pk]["people"], [self.me.pk, self.author.pk, two_projects.pk])
        self.assertEqual([data["steps"][key]["cost"] for key in paths[self.peer.pk]["steps"]], [2])
        self.assertEqual([data["steps"][key]["cost"] for key in paths[two_projects.pk]["steps"]], [1, 1])
        self.assertEqual(self.targets(self.graph(distance=3)), [self.bridge.pk])
        self.assertEqual(self.targets(self.graph(distance=4)), [self.alum.pk])
        self.assertEqual(self.targets(self.graph(distance=5)), [self.far.pk])
        self.assertEqual(self.targets(self.graph(type="projects", distance=3)), [])
        self.assertEqual(self.targets(self.graph(type="groups", distance=1)), [])

    def test_shortest_sum_then_project_count_and_all_reasons(self):
        # Direct group costs 2. Three projects cost 3 and must not win.
        self.team(self.author, "Мост", self.bridge)
        self.team(self.bridge, "Лаборатория", self.peer)
        data = self.graph(mode="to", person=self.peer.pk, distance=6)
        self.assertEqual(data["routes"][0]["people"], [self.me.pk, self.peer.pk])
        self.assertEqual(data["routes"][0]["total"], 2)
        # Now two projects also cost 2 and win the tie.
        self.team(self.author, "Ракета", self.peer)
        data = self.graph(mode="to", person=self.peer.pk, distance=6)
        self.assertEqual(data["routes"][0]["people"], [self.me.pk, self.author.pk, self.peer.pk])
        self.team(self.me, "Второй проект", self.peer, self.me)
        data = self.graph(mode="to", person=self.peer.pk, distance=6)
        self.assertEqual(data["routes"][0]["total"], 1)
        step = next(iter(data["steps"].values()))
        self.assertEqual(step["group"], self.me.study_group)
        self.assertEqual(step["projects"][0]["title"], "Второй проект")
        groups = self.graph(mode="to", person=self.peer.pk, type="groups", distance=2)
        self.assertEqual(groups["routes"][0]["total"], 2)
        self.assertTrue(next(iter(groups["steps"].values()))["projects"])
        self.assertEqual(self.targets(self.graph(mode="to", person=self.bridge.pk, distance=1)), [])

    def test_via_requires_mediator_and_includes_prefix(self):
        # Миша also has a cheaper direct path. Through Лера must still include her.
        self.team(self.me, "Напрямую", self.bridge)
        data = self.graph(mode="via", person=self.author.pk, distance=3)
        self.assertEqual(self.targets(data), [self.bridge.pk])
        route = data["routes"][0]
        self.assertEqual(route["people"], [self.me.pk, self.author.pk, self.bridge.pk])
        self.assertEqual([data["steps"][key]["cost"] for key in route["steps"]], [1, 2])
        self.assertEqual(route["total"], 3)
        self.assertEqual(self.targets(self.graph(mode="via", person=self.author.pk, type="projects", distance=3)), [])
        # Never turn back through the origin to reach its unrelated group.
        self.assertEqual(self.targets(self.graph(mode="via", person=self.author.pk, distance=4)), [self.alum.pk])
        for route in self.graph(mode="via", person=self.author.pk, distance=5)["routes"]:
            self.assertEqual(len(route["people"]), len(set(route["people"])))
        self.assertEqual(self.graph(mode="via", person=self.far.pk, distance=1)["reason"], "mediator_unreachable")
        prefix = self.graph(mode="via", person=self.author.pk, distance=1)
        self.assertEqual(prefix["routes"], [])
        self.assertEqual(prefix["prefix"]["people"], [self.me.pk, self.author.pk])
        self.assertEqual(prefix["prefix"]["total"], 1)

    def test_page_stars_details_and_boundaries(self):
        for i in range(25):
            self.person(f"Группа {i}", self.me.study_group)
        first = self.graph(distance=2)
        second = self.graph(distance=2, after=first["after"])
        self.assertEqual(first["total"], 26)
        self.assertEqual(len(first["routes"]), 18)
        self.assertIsNone(second["after"])
        self.assertFalse(set(self.targets(first)) & set(self.targets(second)))
        for data in (first, second, self.graph(mode="to", person=self.alum.pk, distance=4)):
            ids = {person["id"] for person in data["people"]}
            for route in data["routes"]:
                self.assertTrue(set(route["people"]) <= ids)
                self.assertEqual(route["total"], sum(data["steps"][key]["cost"] for key in route["steps"]))
        data = self.graph(mode="to", person=self.alum.pk, distance=4)
        self.assertEqual([p["region"] for p in data["people"] if p["id"] == self.alum.pk], ["alumni:2026"])
        shared = [project for step in data["steps"].values() for project in step["projects"]]
        self.assertIn({"title": self.first.title, "url": reverse("projects:detail", args=[self.first.pk])}, shared)

    def test_unpublished_nodes_projects_and_incomplete_groups(self):
        hidden = self.person("Скрытый", self.me.study_group)
        hidden.member.user.is_active = False
        hidden.member.user.save()
        self.team(hidden, "Скрытый проект", self.far, self.me)
        self.assertNotIn(hidden.pk, self.targets(self.graph(distance=2)))
        self.assertEqual(self.client.get(reverse("map_connections"), {"mode": "to", "person": hidden.pk}).status_code, 404)
        self.assertEqual(self.targets(self.graph(mode="to", person=self.far.pk, distance=4)), [])
        self.author.member.is_active = False
        self.author.member.save()
        self.assertEqual(self.targets(self.graph(mode="to", person=self.bridge.pk, distance=12)), [])
        for code in ("", "1 курс", "103"):
            Profile.objects.filter(pk__in=[self.me.pk, self.peer.pk]).update(study_group=code)
            self.assertEqual(self.targets(self.graph(type="groups", distance=2)), [])

    def test_access_and_parameters(self):
        for params in ({"distance": 0}, {"distance": 13}, {"distance": "1.5"}, {"distance": "a"},
                       {"type": "skills"}, {"mode": "other"}, {"after": "-1"}):
            self.assertEqual(self.client.get(reverse("map_connections"), params).status_code, 400)
        self.assertEqual(self.client.get(reverse("map_connections"), {"mode": "via"}).status_code, 404)
        self.client.force_login(self.person("Читатель").member.user)
        Profile.objects.filter(name="Читатель").delete()
        self.assertEqual(self.graph(), {"needs_profile": True})
        self.client.logout()
        self.assertEqual(self.client.get(reverse("map_connections")).status_code, 302)
