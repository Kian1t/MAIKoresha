from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from club.models import Contribution, Membership, Profile, Project, Skill
from .models import TeamOpening
from .search import PAGE_SIZE


class ProjectsTests(TestCase):
    def setUp(self):
        self.author = get_user_model().objects.create_user("author")
        self.owner = Profile.objects.create(member=Membership.objects.create(user=self.author, is_active=True, show_telegram=True), name="Автор",
                                            telegram_username="club_author", study_group="М8О-103БВ-26")
        self.reader = get_user_model().objects.create_user("reader")
        self.peer = Profile.objects.create(member=Membership.objects.create(user=self.reader, is_active=True), name="Коллега", study_group="М8О-102БВ-26")
        self.client.force_login(self.author)

    def test_storefront_collections_keep_legacy_projects_in_catalog(self):
        recent = Project.objects.create(owner=self.owner, title="Новая карта", description="Описание новой карты")
        old = Project.objects.create(owner=self.owner, title="Старая карта", created_at=timezone.now() - timedelta(days=8))
        legacy = Project.objects.create(owner=self.peer, title="Портал", created_at=None)
        TeamOpening.objects.create(project=old, role="Дизайнер")
        TeamOpening.objects.create(project=legacy, role="Стажёр", closed=True)
        url = reverse("projects:index")

        catalog = self.client.get(url)
        self.assertEqual(catalog.context["projects"], [legacy, old, recent])
        self.assertContains(catalog, "В центре внимания")
        self.assertNotContains(catalog, recent.description)
        self.assertNotContains(catalog, "Дизайнер")
        self.assertContains(self.client.get(reverse("projects:detail", args=[old.pk])), "Дизайнер")

        recruiting = self.client.get(url, {"collection": "recruiting", "q": "дизайнер"})
        self.assertEqual(recruiting.context["projects"], [old])
        self.assertContains(recruiting, 'name="collection" value="recruiting"')
        weekly = self.client.get(url, {"collection": "recent", "q": "карта"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(weekly.context["projects"], [recent])

    def test_gallery_pages_keep_order_filters_and_visibility(self):
        projects = Project.objects.bulk_create(
            [Project(owner=self.owner, title=f"Карта {i}") for i in range(PAGE_SIZE + 3)]
        )
        older_skill = Skill.objects.get(slug="react")
        projects[0].technologies.add(older_skill)
        Project.objects.create(owner=self.owner, title="Другое название")
        hidden = Project.objects.create(owner=self.peer, title="Карта скрыта")
        self.peer.member.is_active = False
        self.peer.member.save()
        url = reverse("projects:index")
        first = self.client.get(url, {"q": "КАрТа"})
        self.assertEqual(first.context["project_count"], len(projects))
        self.assertEqual(first.context["projects"], projects[::-1][:PAGE_SIZE])
        self.assertContains(first, 'value="react"')
        self.assertNotContains(first, hidden.title)
        # A new row arriving before the cursor must not repeat or skip an older project.
        Project.objects.create(owner=self.owner, title="Карта новая")
        following = self.client.get(url + "?" + first.context["next_query"], HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(following.context["projects"], projects[::-1][PAGE_SIZE:])
        self.assertNotContains(following, "data-more-projects")
        # BigAutoField can also issue 19-digit cursors.
        high_id = 10 ** 18
        Project.objects.create(pk=high_id, owner=self.owner, title="Карта")
        before_high = self.client.get(url, {"q": "КАрТа", "before": high_id})
        self.assertNotIn(high_id, [p.pk for p in before_high.context["projects"]])

    def test_owner_loads_team_choices_when_opened(self):
        project = Project.objects.create(owner=self.owner, title="Team")
        url = reverse("projects:detail", args=[project.pk])
        self.assertNotContains(self.client.get(url), 'id="id_profile"')
        self.assertContains(self.client.get(url, {"team": "1"}), 'id="id_profile"')
        fragment = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        form = self.client.get(url, {"team": "1"}, **fragment)
        self.assertNotContains(form, "<nav")
        self.assertContains(form, f'value="{self.peer.pk}"')
        self.peer.member.is_active = False
        self.peer.member.save()
        self.assertNotContains(self.client.get(url, {"team": "1"}, **fragment), f'value="{self.peer.pk}"')
        self.peer.member.is_active = True
        self.peer.member.save()
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(url, {"team": "1"}, **fragment).status_code, 404)

    def test_search_combines_text_stack_and_open_roles(self):
        python = Skill.objects.get(slug="python")
        react = Skill.objects.get(slug="react")
        self.owner.study_group = "М8О-103БВ-26"
        self.owner.save()
        atlas = Project.objects.create(owner=self.owner, title="Атлас", description="Карта кампуса")
        atlas.technologies.add(python)
        TeamOpening.objects.create(project=atlas, role="Дизайнер").skills.add(react)
        legacy = Project.objects.create(owner=self.peer, title="Календарь")
        TeamOpening.objects.create(project=legacy, role="Фронтенд").skills.add(react)
        archive = Project.objects.create(owner=self.peer, title="Архив")
        archive.technologies.add(python)
        TeamOpening.objects.create(project=archive, role="Стажёр", closed=True).skills.add(react)
        url = reverse("projects:index")
        cases = [
            ({"q": "АТЛ КАМП PYTHON ДизАЙ автор 103БВ"}, [atlas]),
            ({"q": "react"}, [legacy, atlas]),
            ({"skill": ["python", "react"]}, [atlas]),
            ({"skill": "python"}, [archive, atlas]),
            ({"skill": "python", "recruiting": "1"}, [atlas]),
            ({"q": "стажёр"}, []),
        ]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.client.get(url, params).context["projects"], expected)
        fragment = self.client.get(url, {"q": "несуществующий"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertContains(fragment, 'data-result-count="0"')
        self.assertContains(fragment, "Проекты не найдены")
        self.assertNotContains(fragment, "<nav")
        self.assertIn("X-Requested-With", fragment.headers["Vary"])

    def test_search_scope_and_header_follow_the_product(self):
        owned = Project.objects.create(owner=self.owner, title="Карта корпуса")
        joined = Project.objects.create(owner=self.peer, title="Карта кампуса")
        Contribution.objects.create(project=joined, profile=self.owner, text="Интерфейс")
        outside = Project.objects.create(owner=self.peer, title="Карта города")
        mine = reverse("projects:mine")
        gallery = reverse("projects:index")
        for url, target in [(mine, mine), (gallery, gallery), (reverse("projects:detail", args=[owned.pk]), gallery),
                            (reverse("projects:new"), gallery)]:
            self.assertContains(self.client.get(url), f'href="{target}?search=1" aria-label="Поиск проектов"')
        self.assertContains(self.client.get(reverse("home")), 'aria-label="Поиск участников"')
        results = self.client.get(mine, {"search": "1", "q": "карта"})
        self.assertEqual(results.context["projects"], [joined, owned])
        self.assertContains(results, f'href="{gallery}?search=1&amp;q=')
        self.assertEqual(self.client.get(gallery, {"q": "карта"}).context["projects"], [outside, joined, owned])
        self.peer.member.is_active = False
        self.peer.member.save()
        self.assertEqual(self.client.get(gallery, {"q": "карта"}).context["projects"], [owned])

    def test_project_stack_can_be_saved_and_cleared(self):
        skill = Skill.objects.get(slug="react")
        fields = {"title": "Портал", "description": "Студенческий клуб", "contribution": "Интерфейс"}
        self.client.post(reverse("projects:new"), {**fields, "technologies": [skill.pk]})
        project = Project.objects.get()
        self.assertEqual(list(project.technologies.all()), [skill])
        self.assertContains(self.client.get(reverse("projects:detail", args=[project.pk])), skill.name)
        edit = reverse("projects:edit", args=[project.pk])
        self.client.post(edit, fields)
        self.assertEqual(list(project.technologies.all()), [skill])
        self.client.post(edit, {**fields, "technologies_present": "1"})
        self.assertFalse(project.technologies.exists())

    def test_role_cards_open_addressed_telegram_draft_without_registering_interest(self):
        skill = Skill.objects.get(slug="react")
        fields = {"title": "Новый проект", "description": "Собираем команду", "contribution": "Проектирование",
                  "openings-TOTAL_FORMS": "2", "openings-INITIAL_FORMS": "0", "openings-0-role": "Фронтенд",
                  "openings-0-skills": [skill.pk], "openings-1-role": "Дизайнер"}
        self.client.post(reverse("projects:new"), {**fields, "openings-0-role": ""})
        self.assertFalse(Project.objects.exists())
        self.client.post(reverse("projects:new"), fields)
        project = Project.objects.get()
        role = project.openings.get(role="Фронтенд")
        self.assertEqual(project.openings.count(), 2)
        self.assertEqual(list(role.skills.all()), [skill])
        url = reverse("projects:telegram_draft", args=[role.pk])
        detail = reverse("projects:detail", args=[project.pk])
        self.assertRedirects(self.client.get(url), detail)
        self.client.force_login(self.reader)
        self.peer.skills.add(skill)
        for route in ("projects:index", "directory", "projects:notices"):
            self.assertContains(self.client.get(reverse(route)), url)
        self.assertNotContains(self.client.get(reverse("home")), url)
        self.assertIn(url, self.client.get(reverse("star_card", args=[self.owner.pk])).json()["html"])
        self.assertContains(self.client.get(detail), url)
        for _ in range(2):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            target = urlsplit(response.url)
            self.assertEqual((target.scheme, target.netloc, target.path), ("https", "t.me", "/club_author"))
            draft = parse_qs(target.query)["text"][0]
            self.assertIn(f"«{project.title}»", draft)
            self.assertIn(f"«{role.role}»", draft)
            self.assertIn(f"Могу взять задачи, где пригодятся {skill.name}.", draft)
            self.assertIn("http://testserver" + reverse("person", args=[self.peer.pk]), draft)
        self.assertFalse(Contribution.objects.filter(project=project, profile=self.peer).exists())
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertContains(self.client.get(reverse("projects:notices")), role.role)
        self.client.force_login(self.author)
        other = project.openings.get(role="Дизайнер")
        self.client.post(reverse("projects:edit", args=[project.pk]), {
            **fields, "openings-INITIAL_FORMS": "2", "openings-0-id": role.pk, "openings-1-id": other.pk, "openings-0-closed": "on",
        })
        self.client.force_login(self.reader)
        self.assertRedirects(self.client.get(url), detail)
        self.assertNotContains(self.client.get(detail), url)

    def test_editing_a_project_only_changes_its_own_openings(self):
        mine = Project.objects.create(owner=self.owner, title="Наш проект")
        other = Project.objects.create(owner=self.peer, title="Проект коллеги")
        first = TeamOpening.objects.create(project=mine, role="Дизайнер")
        second = TeamOpening.objects.create(project=other, role="Аналитик")
        fields = {"title": mine.title, "description": "Команда", "contribution": "Планирование",
                  "openings-TOTAL_FORMS": "1", "openings-INITIAL_FORMS": "1",
                  "openings-0-role": "Редактор", "openings-0-closed": "on"}
        self.client.post(reverse("projects:edit", args=[mine.pk]), {**fields, "openings-0-id": second.pk})
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.role, first.closed), ("Дизайнер", False))
        self.assertEqual((second.project_id, second.role, second.closed), (other.pk, "Аналитик", False))
        self.assertEqual(TeamOpening.objects.count(), 2)

    def test_contact_respects_author_visibility_and_uses_verified_account(self):
        project = Project.objects.create(owner=self.owner, title="Сайт & карта #1")
        opening = TeamOpening.objects.create(project=project, role="R&D / C++")
        url = reverse("projects:telegram_draft", args=[opening.pk])
        detail = reverse("projects:detail", args=[project.pk])
        linked = self.owner.member.linked_accounts.create(provider="telegram", external_id="66", url="https://t.me/confirmed")
        self.client.force_login(self.reader)
        with override_settings(CLUB_PUBLIC_URL="https://club.example"):
            target = urlsplit(self.client.get(url).url)
        self.assertEqual(target.path, "/confirmed")
        draft = parse_qs(target.query)["text"][0]
        self.assertIn("R&D / C++", draft)
        self.assertIn("Сайт & карта #1", draft)
        self.assertIn("https://club.example" + reverse("person", args=[self.peer.pk]), draft)
        self.owner.member.show_telegram = False
        self.owner.member.save()
        self.assertRedirects(self.client.get(url), detail)
        self.assertNotContains(self.client.get(detail), url)
        self.owner.member.show_telegram = True
        self.owner.member.save()
        linked.url = ""
        linked.save()
        self.assertRedirects(self.client.get(url), detail)
        self.assertNotContains(self.client.get(detail), url)

    def test_creating_first_profile_resumes_same_draft(self):
        user = get_user_model().objects.create_user("new")
        member = Membership.objects.create(user=user, is_active=True)
        project = Project.objects.create(owner=self.owner, title="Карта")
        opening = TeamOpening.objects.create(project=project, role="Дизайнер")
        self.client.force_login(user)
        url = reverse("projects:telegram_draft", args=[opening.pk])
        edit = self.client.get(url).url
        self.assertEqual(edit, reverse("edit_profile") + f"?telegram_role={opening.pk}")
        response = self.client.post(edit, {"name": "Имя", "study_group": "М8О-103БВ-26", "skills": [Skill.objects.first().pk]})
        self.assertEqual(response.url, url)
        draft = parse_qs(urlsplit(self.client.get(url).url).query)["text"][0]
        self.assertIn("http://testserver" + reverse("person", args=[member.profile.pk]), draft)

    def test_notice_preferences_and_active_owner(self):
        project = Project.objects.create(owner=self.owner, title="Календарь")
        opening = TeamOpening.objects.create(project=project, role="Разработчик")
        skill = Skill.objects.get(slug="python")
        opening.skills.add(skill)
        feed = reverse("projects:notices")
        self.assertNotContains(self.client.get(feed), opening.role)
        self.client.force_login(self.reader)
        self.assertContains(self.client.get(feed), opening.role)
        self.client.post(reverse("project_alerts"), {"project_alerts": "match"})
        self.assertNotContains(self.client.get(feed), opening.role)
        self.peer.skills.add(skill)
        self.assertContains(self.client.get(feed), opening.role)
        self.client.post(reverse("project_alerts"), {"project_alerts": "off"})
        self.assertNotContains(self.client.get(feed), opening.role)
        self.client.post(reverse("project_alerts"), {"project_alerts": "all"})
        self.owner.member.is_active = False
        self.owner.member.save()
        self.assertNotContains(self.client.get(feed), opening.role)
        self.assertEqual(self.client.get(reverse("projects:telegram_draft", args=[opening.pk])).status_code, 404)

    def test_bell_acknowledges_only_the_opened_snapshot(self):
        project = Project.objects.create(owner=self.owner, title="Портал")
        first = TeamOpening.objects.create(project=project, role="Дизайнер")
        self.client.force_login(self.reader)
        feed = reverse("projects:notices")
        for route in ("home", "directory", "projects:index", "account"):
            page = self.client.get(reverse(route))
            self.assertContains(page, 'data-unread="1"')
            header = page.content.decode().split("</header>", 1)[0]
            self.assertLess(header.index('id="club-search"'), header.index('id="notification-bell"'))
            self.assertLess(header.index('id="notification-bell"'), header.index('class="account-trigger'))
        second = TeamOpening.objects.create(project=project, role="Аналитик")
        def acknowledge(through):
            return self.client.post(feed, {"through": through}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(acknowledge(first.pk).status_code, 204)
        self.assertContains(self.client.get(feed), 'data-unread="1"')
        self.assertEqual(acknowledge(second.pk).status_code, 204)
        self.assertEqual(acknowledge(first.pk).status_code, 204)
        page = self.client.get(reverse("projects:index"))
        self.assertContains(page, 'class="notification-badge" hidden')
        self.assertContains(self.client.get(feed), second.role)
        self.assertEqual(acknowledge("bad").status_code, 400)
        self.assertEqual(self.owner.member.last_seen_opening_id, 0)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("login")), 'id="notification-bell"')

    def test_only_owner_can_add_teammate_after_a_conversation(self):
        project = Project.objects.create(owner=self.owner, title="Карта МАИ")
        opening = TeamOpening.objects.create(project=project, role="Дизайнер")
        self.client.force_login(self.reader)
        self.client.get(reverse("projects:telegram_draft", args=[opening.pk]))
        url = reverse("projects:add_member", args=[project.pk])
        fields = {"profile": self.peer.pk, "role": "Дизайнер"}
        profile = reverse("person", args=[self.peer.pk])
        self.assertNotContains(self.client.get(profile), "В команде проекта")
        self.assertEqual(self.client.post(url, fields).status_code, 404)
        self.client.force_login(self.author)
        self.assertEqual(self.client.get(url).status_code, 405)
        for _ in range(2):
            self.assertRedirects(self.client.post(url, fields), reverse("projects:detail", args=[project.pk]))
        self.assertEqual(Contribution.objects.get(project=project, profile=self.peer).role, "Дизайнер")
        self.assertContains(self.client.get(profile), "В команде проекта")
        self.client.force_login(self.reader)
        self.assertContains(self.client.get(reverse("projects:mine")), project.title)
        self.owner.member.is_active = False
        self.owner.member.save()
        self.assertNotContains(self.client.get(profile), "В команде проекта")

    def test_publish_from_projects_and_read_from_club(self):
        fields = {"title": "Атлас", "description": "Карта кампуса", "result_url": "https://example.org/atlas", "contribution": "Дизайн карты"}
        result = self.client.post(reverse("projects:new"), fields)
        project = Project.objects.get()
        self.assertRedirects(result, reverse("projects:detail", args=[project.pk]))
        self.assertContains(self.client.get(reverse("person", args=[self.owner.pk])), fields["contribution"])
        self.assertContains(self.client.get(reverse("projects:index")), project.title)
        self.assertContains(self.client.get(reverse("projects:mine")), project.title)
        self.client.force_login(self.reader)
        self.assertNotContains(self.client.get(reverse("projects:mine")), project.title)
        Contribution.objects.create(project=project, profile=self.peer, text="Вёрстка")
        self.assertContains(self.client.get(reverse("projects:mine")), project.title)
        self.assertEqual(self.client.post(reverse("projects:edit", args=[project.pk]), fields).status_code, 404)

    def test_project_visibility_matches_membership(self):
        project = Project.objects.create(owner=self.owner, title="Атлас", description="Карта", result_url="https://example.org")
        Contribution.objects.create(project=project, profile=self.peer, text="Вёрстка")
        self.peer.member.is_active = False
        self.peer.member.save()
        detail = reverse("projects:detail", args=[project.pk])
        self.assertNotContains(self.client.get(detail), self.peer.name)
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(detail).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(detail).status_code, 302)
        self.peer.member.is_active = True
        self.peer.member.save()
        self.owner.member.is_active = False
        self.owner.member.save()
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertNotContains(self.client.get(reverse("projects:index")), project.title)
