from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Contribution, Membership, Profile, Project, Skill


class ClubFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = get_user_model().objects.create_user("author")
        cls.reader = get_user_model().objects.create_user("reader")
        cls.membership = Membership.objects.create(user=cls.author, is_active=True, show_telegram=True)
        Membership.objects.create(user=cls.reader, is_active=True)
        cls.skill = Skill.objects.get(slug="backend")

    def save_profile(self, **changes):
        fields = {
            "name": "Автор проекта", "study_group": "М8О-103БВ-26",
            "skills": [self.skill.pk], "telegram_username": "https://t.me/club_author",
        }
        return self.client.post(reverse("edit_profile"), {**fields, **changes})

    def publish_work(self):
        self.client.force_login(self.author)
        self.assertRedirects(self.client.get(reverse("home")), reverse("complete_profile"))
        self.assertRedirects(self.save_profile(), reverse("add_project"))
        profile = Profile.objects.get(member=self.membership)
        Profile.objects.create(member=self.reader.membership, name="Читатель", study_group="М8О-102БВ-26")
        fields = {
            "title": "Календарь", "description": "Расписание группы.",
            "contribution": "Настроил обновления.", "result_url": "https://example.org/calendar",
        }
        self.assertRedirects(self.client.post(reverse("add_project"), fields), reverse("person", args=[profile.pk]))
        return profile, fields

    def test_two_members_find_work_and_contact_visibility_changes(self):
        profile, _ = self.publish_work()
        page = reverse("person", args=[profile.pk])
        self.client.force_login(self.reader)
        self.assertContains(self.client.get(reverse("directory"), {"skill": "backend"}), profile.name)
        self.assertNotContains(self.client.get(reverse("directory"), {"skill": "ml"}), profile.name)
        result = self.client.get(page)
        self.assertContains(result, "https://example.org/calendar")
        self.assertContains(result, "Настроил обновления.")
        self.assertContains(result, "https://t.me/club_author")
        self.client.force_login(self.author)
        self.client.post(reverse("telegram_visibility"), {"visible": "0"})
        self.client.force_login(self.reader)
        result = self.client.get(page)
        self.assertNotContains(result, "club_author")
        self.assertIn("no-store", result.headers["Cache-Control"])

    def test_edit_project_and_forbid_other_members(self):
        profile, fields = self.publish_work()
        project = Project.objects.get(owner=profile)
        url = reverse("edit_project", args=[project.pk])
        self.assertContains(self.client.get(url), fields["contribution"])
        self.client.post(url, {**fields, "contribution": "Добавил экспорт."})
        self.assertEqual(Contribution.objects.get(project=project).text, "Добавил экспорт.")
        self.client.force_login(self.reader)
        self.save_profile(name="Второй человек")
        self.assertEqual(self.client.post(url, fields).status_code, 404)
        self.assertEqual(Contribution.objects.get(project=project).text, "Добавил экспорт.")

    def test_profile_save_uses_the_signed_in_member(self):
        other = Profile.objects.create(member=self.membership, name="Автор")
        self.client.force_login(self.reader)
        self.save_profile(name="Читатель", member=self.membership.pk, id=other.pk)
        other.refresh_from_db()
        self.assertEqual(other.name, "Автор")
        self.assertFalse(other.skills.exists())
        own = Profile.objects.get(member__user=self.reader)
        self.assertEqual(own.name, "Читатель")
        self.assertEqual(list(own.skills.all()), [self.skill])

    def test_group_code_is_the_source_for_profile_map_and_search(self):
        self.client.force_login(self.author)
        map_page = self.client.get(reverse("home"))
        self.assertRedirects(map_page, reverse("complete_profile"))
        self.assertContains(self.save_profile(study_group=""), "Укажите группу МАИ.")
        self.assertContains(self.save_profile(study_group="неполный код"), "Введите полное обозначение")
        form_page = self.client.get(reverse("edit_profile"))
        self.assertNotContains(form_page, 'name="study_year"')
        self.assertNotContains(form_page, 'name="is_graduate"')
        self.save_profile(study_group=" m8o – 103бв – 26 ", study_year="5", is_graduate="on")
        profile = Profile.objects.get(member=self.membership)
        self.assertEqual((profile.study_group, profile.study_year), ("М8О-103БВ-26", 1))
        self.assertFalse(profile.is_graduate)
        info = profile.group_info
        self.assertEqual((info.institute, info.number, info.education, info.admission_year),
                         (8, "03", "Базовое высшее образование", 2026))
        second = Profile.objects.create(member=self.reader.membership, name="Другой институт", study_group="М3О-103БВ-26")
        map_page = self.client.get(reverse("home"))
        self.assertContains(map_page, 'id="self-pointer"')
        sky = map_page.context["sky"]
        self.assertEqual([p["id"] for p in sky["people"]], [profile.pk])
        clusters = sky["galaxies"][0]["clusters"]
        self.assertEqual({c["label"] for c in clusters}, {"103"})
        self.assertEqual(len({c["full"] for c in clusters}), 2)
        query = {"year": "1", "institute": "8", "program": "БВ", "admission": "2026", "group": "M8O-103БВ-26"}
        for route in ["home", "directory", "find_people", "map_results"]:
            rows = self.client.get(reverse(route), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest").context["matches"]
            self.assertEqual([row["person"] for row in rows], [profile])
        # Existing partial group labels remain editable without inventing a cohort.
        Profile.objects.filter(pk=second.pk).update(study_group="М8О · 2 курс", study_year=2)
        self.client.force_login(self.reader)
        self.save_profile(study_group="М8О · 2 курс")
        second.refresh_from_db()
        self.assertEqual((second.study_group, second.study_year), ("М8О · 2 курс", 2))

    def test_only_active_members_have_access(self):
        profile, _ = self.publish_work()
        page = reverse("person", args=[profile.pk])
        self.client.logout()
        for name in ("directory", "edit_profile", "add_project"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
        self.assertRedirects(self.client.get(page), reverse("login") + "?next=" + page)
        self.membership.is_active = False
        self.membership.save()
        self.client.force_login(self.author)
        self.assertEqual(self.client.get(page).status_code, 403)
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(page).status_code, 404)
        self.assertNotContains(self.client.get(reverse("directory")), profile.name)

    def test_invalid_contact_and_result_links_are_not_saved(self):
        self.client.force_login(self.author)
        result = self.save_profile(telegram_username="https://other.example/club_author")
        self.assertTrue(result.context["form"].has_error("telegram_username"))
        self.assertFalse(Profile.objects.exists())
        self.save_profile()
        result = self.client.post(reverse("add_project"), {
            "title": "Проект", "description": "Демо", "result_url": "ftp://example.org/work",
            "contribution": "Данные",
        })
        self.assertTrue(result.context["form"].has_error("result_url"))
        self.assertFalse(Project.objects.exists())

    def test_old_demo_entry_is_closed(self):
        self.assertEqual(self.client.post("/demo/enter/", {"account": "demo-lera"}).status_code, 404)
