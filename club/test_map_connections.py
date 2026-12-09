from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.test import TestCase
from django.urls import reverse

from .models import Contribution, Membership, Profile, Project, Skill, WorkExperience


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

    def test_shared_filters_restrict_targets_but_keep_the_complete_chain(self):
        self.bridge.skills.set(Skill.objects.filter(slug__in=["python", "sql"]))
        self.bridge.seeks_project = True
        self.bridge.save()
        WorkExperience.objects.create(profile=self.bridge, organization="Лаборатория", role="Аналитик",
                                      is_current=False, start="2024-01-01", end="2024-11-01")
        common = {"lens": "connections", "type": "all", "skill": ["python", "sql"],
                  "group": self.bridge.study_group, "year": "2", "institute": "8",
                  "program": self.bridge.group_info.program, "admission": "2025", "experience": "junior",
                  "seeking": "project", "company": "Лаборатория", "period": "past", "q": "Миша", "search": "0"}
        for selection in [{"mode": "from", "distance": "3"},
                          {"mode": "via", "person": str(self.author.pk), "distance": "3"},
                          {"mode": "to", "person": str(self.bridge.pk), "distance": "5"}]:
            query = {**common, **selection}
            graph = self.graph(**query)
            self.assertEqual(self.targets(graph), [self.bridge.pk])
            self.assertEqual(graph["routes"][0]["people"], [self.me.pk, self.author.pk, self.bridge.pk])
            self.assertEqual({person["id"] for person in graph["people"]}, {self.me.pk, self.author.pk, self.bridge.pk})
            for route in ["home", "directory", "map_results"]:
                result = self.client.get(reverse(route), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                self.assertEqual([row["person"] for row in result.context["matches"]], [self.bridge])
            for route in ["home", "directory"]:
                page = self.client.get(reverse(route), query)
                self.assertFalse(page.context["search_open"])
                preserved = QueryDict(page.context["people_query"])
                for key, value in query.items():
                    self.assertEqual(preserved.getlist(key), value if isinstance(value, list) else [value])
                for other in ["home", "directory"]:
                    self.assertContains(page, f'href="{reverse(other)}?{preserved.urlencode().replace("&", "&amp;")}"')
                self.assertContains(page, 'data-mode="connections" aria-pressed="true"')
                self.assertNotContains(page, 'data-mode="skills"')
                self.assertNotContains(page, 'data-mode="opportunities"')
                for field in ["skill", "group", "year", "institute", "program", "admission", "experience", "seeking", "company", "period", "role", "can_tell", "can_refer", "recruiting", "mode", "distance", "type", "person", "project"]:
                    self.assertContains(page, f'name="{field}"')
            for change in [{"skill": ["react"]}, {"type": "projects"}]:
                self.assertEqual(self.targets(self.graph(**{**query, **change})), [])
                page = self.client.get(reverse("directory"), {**query, **change})
                self.assertEqual(page.context["matches"], [])

    def test_choose_connection_person_from_directory_search(self):
        hidden = self.person("Лера скрытая")
        hidden.member.is_active = False
        hidden.member.save()
        result = self.client.get(reverse("connection_people"), {"q": "ЛЕРА"}).json()
        self.assertEqual([p["id"] for p in result["people"]], [self.author.pk])
        self.client.logout()
        self.assertEqual(self.client.get(reverse("connection_people")).status_code, 302)

    def test_all_equal_shortest_paths_include_group_and_every_project_mediator(self):
        mediator = self.person("Другой соавтор")
        self.team(self.me, "Вторая ветка", mediator)
        self.team(self.author, "Через Леру", self.peer)
        self.team(mediator, "Через другого", self.peer)
        query = {"mode": "to", "person": self.peer.pk, "distance": 4}
        result = self.graph(**query)
        family = result["routes"][0]
        self.assertEqual(family["path_count"], "3")
        self.assertEqual(family["total"], 2)
        self.assertCountEqual(family["all_people"], [self.me.pk, self.peer.pk, self.author.pk, mediator.pk])
        self.assertEqual(len(family["all_steps"]), 5)
        variants = self.graph(**query, variant_target=self.peer.pk)
        self.assertEqual([r["total"] for r in variants["routes"]], [2, 2, 2])
        self.assertCountEqual([r["people"] for r in variants["routes"]],
            [[self.me.pk, self.peer.pk], [self.me.pk, self.author.pk, self.peer.pk], [self.me.pk, mediator.pk, self.peer.pk]])
        self.assertEqual(variants["routes"][-1]["people"], [self.me.pk, self.peer.pk])
        self.assertEqual(self.graph(**{**query, "type": "projects"})["routes"][0]["path_count"], "2")
        self.assertEqual(self.graph(**{**query, "type": "groups"})["routes"][0]["path_count"], "1")
        circle = self.graph(distance=2)
        self.assertEqual(next(r for r in circle["routes"] if r["target"] == self.peer.pk)["path_count"], "3")

    def test_many_alternatives_use_compact_graph_and_paginated_details(self):
        previous = [self.me]
        for layer in range(5):
            current = [self.person(f"Узел {layer}-{i}") for i in range(3)]
            for a in previous:
                for b in current:
                    self.team(a, f"Ребро {a.pk}-{b.pk}", b)
            previous = current
        target = self.person("Цель")
        for person in previous:
            self.team(person, f"Финиш {person.pk}", target)
        query = {"mode": "to", "person": target.pk, "distance": 6}
        family = self.graph(**query)["routes"][0]
        self.assertEqual(family["path_count"], "243")
        self.assertEqual(len(family["all_people"]), 17)
        self.assertEqual(len(family["all_steps"]), 42)
        first = self.graph(**query, variant_target=target.pk)
        second = self.graph(**query, variant_target=target.pk, after=first["after"])
        self.assertEqual(len(first["routes"]), 18)
        self.assertEqual(first["after"], 18)
        self.assertFalse({tuple(r["people"]) for r in first["routes"]} & {tuple(r["people"]) for r in second["routes"]})

    def test_via_includes_equal_shortest_prefixes_and_no_repeated_people(self):
        mediator = self.person("Посредник")
        second = self.person("Вторая ветка")
        target = self.person("Цель через посредника")
        self.team(self.me, "Начало второй", second)
        self.team(self.author, "Первая к посреднику", mediator)
        self.team(second, "Вторая к посреднику", mediator)
        self.team(mediator, "После посредника", target)
        query = {"mode": "via", "person": mediator.pk, "distance": 3}
        family = next(r for r in self.graph(**query)["routes"] if r["target"] == target.pk)
        self.assertEqual(family["path_count"], "2")
        variants = self.graph(**query, variant_target=target.pk)["routes"]
        self.assertEqual(len(variants), 2)
        for route in variants:
            self.assertIn(mediator.pk, route["people"])
            self.assertEqual(len(route["people"]), len(set(route["people"])))

    def test_via_reuses_teams_but_respects_each_blocked_prefix_and_team_changes(self):
        second = self.person("Второй путь")
        mediator = self.person("Посредник")
        self.team(self.me, "Второе начало", second)
        first_leg = self.team(self.author, "Первая ветвь", mediator)
        self.team(second, "Вторая ветвь", mediator)
        query = {"mode": "via", "person": mediator.pk, "type": "projects", "distance": 3}
        data = self.graph(**query)
        by_target = {r["target"]: r["people"] for r in data["routes"]}
        self.assertEqual(by_target[self.author.pk], [self.me.pk, second.pk, mediator.pk, self.author.pk])
        self.assertEqual(by_target[second.pk], [self.me.pk, self.author.pk, mediator.pk, second.pk])
        first_leg.contributions.filter(profile=mediator).delete()
        self.assertFalse(self.graph(**query)["routes"])

    def test_shorter_continuation_via_another_prefix_excludes_target_from_outer_circle(self):
        second = self.person("Вторая ветвь")
        mediator = self.person("Посредник")
        first_hop = self.person("Дальняя ветвь")
        second_hop = self.person("Второй шаг")
        target = self.person("Цель")
        self.team(self.me, "Второе начало", second)
        self.team(self.author, "Первая к посреднику", mediator)
        self.team(second, "Вторая к посреднику", mediator)
        self.team(self.author, "Короткое продолжение", target)
        self.team(mediator, "Первый шаг", first_hop)
        self.team(first_hop, "Второй шаг", second_hop)
        self.team(second_hop, "Третий шаг", target)
        params = {"mode": "via", "person": mediator.pk, "type": "projects"}
        self.assertIn(target.pk, self.targets(self.graph(**params, distance=4)))
        self.assertNotIn(target.pk, self.targets(self.graph(**params, distance=5)))
