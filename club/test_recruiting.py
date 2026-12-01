from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Contribution, Membership, Profile, Project, Skill, SkillSuggestion, WorkExperience


class RecruitingTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("candidate")
        self.member = Membership.objects.create(user=self.owner, is_active=True)
        self.profile = Profile.objects.create(member=self.member, name="Алёна", study_group="8", opportunity="internship")
        self.profile.skills.set(Skill.objects.filter(slug__in=["python", "sql"]))
        self.reader = get_user_model().objects.create_user("reader")
        other = Membership.objects.create(user=self.reader, is_active=True)
        Profile.objects.create(member=other, name="Борис", study_group="8")
        self.client.force_login(self.owner)
        self.job = {"organization": "Лаборатория", "role": "Аналитик", "start": "2024-01", "end": "2024-11", "description": "Собрала отчёт"}

    def test_search_combines_skills_unicode_text_and_overlapping_experience(self):
        for start in ["2024-01", "2024-05"]:
            self.assertRedirects(self.client.post(reverse("add_job"), {**self.job, "start": start}), reverse("person", args=[self.profile.pk]))
        self.client.force_login(self.reader)
        query = {"q": "аналитик ЛАБОРАТОРИЯ", "skill": ["python", "sql"], "experience": "junior", "opportunity": "internship"}
        result = self.client.get(reverse("find_people"), query)
        self.assertContains(result, self.profile.name)
        self.assertContains(result, "11 мес.")
        for changes in [{"experience": "middle"}, {"opportunity": "job"}, {"skill": ["python", "react"]}]:
            self.assertNotContains(self.client.get(reverse("find_people"), {**query, **changes}), self.profile.name)
        self.member.is_active = False
        self.member.save()
        self.assertNotContains(self.client.get(reverse("find_people"), query), self.profile.name)

    def test_map_results_and_directory_apply_the_same_filters(self):
        self.client.force_login(self.reader)
        query = {"skill": ["sql", "python"], "opportunity": "internship"}
        for route in ("home", "map_results", "directory"):
            for params, expected in [(query, [self.profile]), ({**query, "q": "Борис"}, [])]:
                with self.subTest(route=route, params=params):
                    page = self.client.get(reverse(route), params, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                    self.assertEqual([row["person"] for row in page.context["matches"]], expected)
        self.member.is_active = False
        self.member.save()
        self.assertNotContains(self.client.get(reverse("map_results"), query), self.profile.name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("map_results")).status_code, 302)

    def test_map_and_directory_navigation_preserve_filters_and_panel_state(self):
        query = {"skill": ["python", "sql"], "q": "Алёна", "search": "0"}
        for route in ("directory", "home"):
            page = self.client.get(reverse(route), query)
            self.assertFalse(page.context["search_open"])
            result = self.client.get(reverse(route), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual([row["person"] for row in result.context["matches"]], [self.profile])
            self.assertEqual(page.context["open_search_url"], reverse(route, query={**query, "search": "1"}))
            for other in ("home", "directory"):
                self.assertContains(page, f'href="{reverse(other, query=query).replace("&", "&amp;")}"')
            self.assertContains(page, 'aria-label="Аккаунт"')
            self.assertNotContains(page, "Фильтры на карте")
        partial = self.client.get(reverse("directory"), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertContains(partial, 'class="map-catalog"')
        self.assertContains(partial, 'class="cards people-grid"')
        self.assertContains(partial, self.profile.name, count=1)
        self.assertNotContains(partial, '<summary>Каталог')
        self.assertNotContains(partial, 'id="club-search"')
        self.assertNotContains(partial, "Борис")
        self.assertIn("X-Requested-With", partial.headers["Vary"])
        self.assertTrue(self.client.get(reverse("find_people")).context["search_open"])

    def test_group_and_year_filters_combine_with_experience_and_legacy_course(self):
        self.profile.study_group = "М8О · 2 курс"
        self.profile.save()
        self.client.post(reverse("add_job"), self.job)
        query = {"group": "м8о · 2 курс", "year": "2", "experience": "junior", "skill": "sql"}
        for route in ("find_people", "home", "map_results", "directory"):
            for filters, expected in [(query, [self.profile]), ({**query, "group": "8"}, []), ({**query, "year": "1"}, [])]:
                result = self.client.get(reverse(route), filters, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                self.assertEqual([r["person"] for r in result.context["matches"]], expected)
        self.profile.study_year = 3
        self.profile.save()
        result = self.client.get(reverse("find_people"), {**query, "year": "3"})
        self.assertEqual([r["person"] for r in result.context["matches"]], [self.profile])

    def test_job_validation_edit_delete_and_ownership(self):
        self.client.post(reverse("add_job"), {**self.job, "end": "2023-01"})
        self.assertFalse(WorkExperience.objects.exists())
        self.client.post(reverse("add_job"), {**self.job, "end": ""})
        job = WorkExperience.objects.get()
        self.assertIsNone(job.end)
        url = reverse("edit_job", args=[job.pk])
        self.client.post(url, {**self.job, "role": "Разработчик"})
        self.assertContains(self.client.get(reverse("person", args=[self.profile.pk])), "Разработчик")
        self.client.force_login(self.reader)
        self.assertEqual(self.client.post(url, {"action": "delete"}).status_code, 404)
        self.client.force_login(self.owner)
        self.client.post(url, {"action": "delete"})
        self.assertFalse(WorkExperience.objects.exists())

    def test_project_and_availability_filters_combine_with_skills_on_both_views(self):
        from projects.models import TeamOpening
        other = Profile.objects.get(member__user=self.reader)
        project = Project.objects.create(owner=self.profile, title="Команда")
        Contribution.objects.create(project=project, profile=self.profile)
        Contribution.objects.create(project=project, profile=other)
        opening = TeamOpening.objects.create(project=project, role="Фронтенд")
        other.opportunity = "project"
        other.save()
        for query, expected in [
            ({"lens": "projects", "project": project.pk}, [self.profile, other]),
            ({"lens": "projects", "project": project.pk, "skill": ["python", "sql"]}, [self.profile]),
            ({"availability": "recruiting"}, [self.profile]),
            ({"availability": "seeking"}, [other]),
            ({"availability": "either"}, [self.profile, other]),
            ({"lens": "projects", "project": project.pk, "availability": "recruiting", "skill": "python"}, [self.profile]),
            ({"availability": "seeking", "skill": "python"}, []),
            ({"lens": "projects", "project": "invalid"}, []),
        ]:
            for route in ["home", "directory", "map_results"]:
                result = self.client.get(reverse(route), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                self.assertEqual([row["person"] for row in result.context["matches"]], expected)
        opening.closed = True
        opening.save()
        self.assertEqual(self.client.get(reverse("directory"), {"availability": "recruiting"}).context["matches"], [])
        self.member.is_active = False
        self.member.save()
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(reverse("directory"), {"lens": "projects", "project": project.pk}).context["matches"], [])

    def test_proposal_moderation_and_duplicate_handling(self):
        path = reverse("suggest_skill")
        form = {"name": "Радиосвязь", "category": "Инженерия и электроника", "reason": "Работа с антеннами"}
        self.client.post(path, form)
        self.client.post(path, {**form, "name": "РАДИОСВЯЗЬ"})
        self.assertEqual(SkillSuggestion.objects.count(), 1)
        self.assertFalse(Skill.objects.filter(name=form["name"]).exists())
        item = SkillSuggestion.objects.get()
        admin = get_user_model().objects.create_superuser("admin", password=None)
        self.client.force_login(admin)
        response = self.client.post(reverse("admin:club_skillsuggestion_changelist"), {"action": "approve", "_selected_action": [item.pk]})
        self.assertEqual(response.status_code, 302)
        skill = Skill.objects.get(name=form["name"])
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("edit_profile")), skill.name)
        self.assertContains(self.client.get(reverse("find_people")), skill.name)
        self.assertContains(self.client.get(path), "Добавлен")
        self.assertContains(self.client.post(path, form), "уже есть")
        self.client.logout()
        for name in ["find_people", "add_job", "suggest_skill"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
