import base64
import hashlib
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from . import providers
from .models import Membership, Profile, Skill


@override_settings(HH_CLIENT_ID="hh-app", HH_CLIENT_SECRET="hh-secret", HH_CONTACT_EMAIL="club@example.org",
                   TELEGRAM_CLIENT_ID="1234", TELEGRAM_CLIENT_SECRET="tg-secret")
class ConnectionTests(TestCase):
    def setUp(self):
        self.member = Membership.objects.create(user=get_user_model().objects.create_user("member"), is_active=True)
        self.client.force_login(self.member.user)

    def start(self, provider, *, action="connect", **options):
        result = self.client.post(reverse(provider + "_" + action), options)
        self.assertEqual(result.status_code, 302)
        return {key: values[0] for key, values in parse_qs(urlsplit(result.url).query).items()}

    def finish(self, provider, state):
        response = self.client.get(reverse(provider + "_callback"), {"code": "authorized", "state": state})
        self.assertRedirects(response, reverse("edit_profile") + "?section=settings#service-" + provider)

    def profile(self):
        return Profile.objects.create(member=self.member, name="Имя в клубе", study_group="М8О-103БВ-26")

    @patch("club.providers.read_json")
    def test_hh_import_and_public_resume(self, http):
        profile = self.profile()
        skill = Skill.objects.first()
        http.side_effect = [
            {"access_token": "private-token"}, {"id": "55", "is_applicant": True, "first_name": "Анна", "last_name": "Ли"},
            {"items": [
                {"id": "a1", "access": {"type": {"id": "clients"}}, "status": {"id": "published"}, "updated_at": "2026"},
                {"id": "b2", "access": {"type": {"id": "everyone"}}, "status": {"id": "published"}, "updated_at": "2025"},
            ]},
            {"title": "Дизайнер", "skill_set": [skill.name], "total_experience": {"months": 32},
             "area": {"name": "Москва"}, "contact": [{"value": "private@example.org"}]},
        ]
        params = self.start("hh")
        self.assertEqual(params["role"], "applicant")
        self.finish("hh", params["state"])
        self.assertEqual(http.call_args_list[-1].args[0], "https://api.hh.ru/resumes/b2")
        self.assertEqual(http.call_args_list[1].kwargs["headers"]["Authorization"], "Bearer private-token")
        linked = self.member.linked_accounts.get()
        self.assertEqual(linked.details["name"], "Анна Ли")
        self.assertNotIn("contact", linked.details)
        form = self.client.get(reverse("edit_profile"), {"source": "hh"}).context["form"]
        self.assertEqual(form["name"].value(), "Анна Ли")
        self.assertEqual(form["desired_role"].value(), "Дизайнер")
        self.assertIn(skill.pk, form["skills"].value())
        profile.refresh_from_db()
        self.assertEqual(profile.name, "Имя в клубе")
        editor = self.client.get(reverse("edit_profile"))
        self.assertContains(editor, "32 мес.")
        page = self.client.get(reverse("person", args=[profile.pk]))
        self.assertContains(page, 'href="https://hh.ru/resume/b2"')
        self.assertNotContains(page, "private@example.org")
        self.assertNotContains(page, "Анна Ли")

    @patch("club.providers.read_json")
    def test_resume_visibility_and_reauthorization(self, http):
        self.profile()
        for visibility, consent, visible in [
            ("clients", True, False), ("direct", False, False), ("direct", True, True), ("no_one", True, False),
        ]:
            with self.subTest(visibility=visibility, consent=consent):
                http.side_effect = [{"access_token": "test"}, {"id": "33", "is_applicant": True},
                                    {"items": [{"id": "bc", "access": {"type": {"id": visibility}},
                                                "status": {"id": "published"}}]}, {"title": "Аналитик"}]
                self.finish("hh", self.start("hh", share_direct="on" if consent else "")["state"])
                linked = self.member.linked_accounts.get()
                self.assertEqual(bool(linked.url), visible)
                self.assertEqual(linked.details["role"], "Аналитик")
        http.side_effect = [{"access_token": "ok"}, {"id": "33", "is_applicant": True}, {"items": []}]
        self.finish("hh", self.start("hh")["state"])
        self.assertEqual(self.member.linked_accounts.get().url, "")

    def telegram(self, claims=None, *, params=None, sign_with_other_key=False):
        if params is None:
            params = self.start("telegram")
        self.assertEqual(params["scope"], "openid profile")
        now = int(time.time())
        payload = {"sub": "subject42", "aud": "1234", "iss": providers.TELEGRAM_ISSUER, "iat": now, "exp": now + 600,
                   "id": 987654321, "given_name": "Антон", "family_name": "Ли", "preferred_username": "anton_mai",
                   **(claims or {})}
        signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048) if sign_with_other_key else signing_key
        signed = jwt.encode(payload, signing_key, algorithm="RS256", headers={"kid": "sample"})
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        keys = jwt.PyJWKClient(providers.telegram_keys.uri)
        with (
            patch.object(providers, "read_json", return_value={"id_token": signed}) as exchange,
            patch.object(providers, "telegram_keys", keys),
            patch.object(keys, "fetch_data", return_value={"keys": [{**jwk, "kid": "sample", "alg": "RS256"}]}),
        ):
            response = self.client.get(reverse("telegram_callback"), {"code": "authorized", "state": params["state"]})
            form = exchange.call_args.kwargs["form"]
            self.assertEqual(form["redirect_uri"], params["redirect_uri"])
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), params["code_challenge"])
            self.assertEqual(params["code_challenge_method"], "S256")
            return response

    def test_telegram_link_then_login_with_changed_handle(self):
        self.profile()
        params = self.start("telegram")
        # A stale return from another tab must not discard this tab's request.
        with patch.object(providers, "read_json") as exchange:
            self.client.get(reverse("telegram_callback"), {"state": "obsolete", "code": "old"}, follow=True)
            exchange.assert_not_called()
        response = self.telegram(params=params)
        settings_url = reverse("edit_profile") + "?section=settings#service-telegram"
        self.assertRedirects(response, settings_url, fetch_redirect_response=False)
        page = self.client.get(settings_url)
        row = page.content.decode().split('id="service-telegram">', 1)[1].split("</article>", 1)[0]
        self.assertIn("Аккаунт Telegram подключён", row)
        self.assertIn("Отвязать Telegram", row)
        self.assertNotIn("Привязать Telegram", row)
        self.assertEqual(self.member.linked_accounts.get().external_id, "subject42")

        self.client.logout()
        params = self.start("telegram", action="login")
        response = self.telegram({"preferred_username": "renamed"}, params=params)
        self.assertRedirects(response, reverse("home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.member.user_id)

    def test_signed_telegram_visibility_toggles_and_disconnect(self):
        profile = self.profile()
        self.client.post(reverse("telegram_visibility"), {"visible": "1"})
        self.telegram()
        page = reverse("person", args=[profile.pk])
        self.assertContains(self.client.get(page), 'href="https://t.me/anton_mai"')
        self.assertEqual(self.member.linked_accounts.get().details["name"], "Антон Ли")
        edit = self.client.get(reverse("edit_profile")).context["form"]
        self.assertNotIn("telegram_username", edit.fields)
        self.client.post(reverse("edit_profile"), {"name": profile.name, "study_group": profile.study_group,
                                                  "skills": [Skill.objects.first().pk]})
        self.assertContains(self.client.get(page), "t.me/anton_mai")
        self.client.post(reverse("telegram_visibility"), {"visible": "0"})
        self.telegram()
        self.assertNotContains(self.client.get(page), "t.me/anton_mai")
        self.client.post(reverse("telegram_disconnect"))
        self.assertFalse(self.member.linked_accounts.exists())

    def test_missing_handle_still_imports_names_for_new_profile(self):
        self.telegram(claims={"preferred_username": None})
        self.assertEqual(self.member.linked_accounts.get().url, "")
        form = self.client.get(reverse("edit_profile")).context["form"]
        self.assertEqual(form["name"].value(), "Антон Ли")
        self.assertNotIn("show_telegram", form.fields)
        self.assertContains(self.client.get(reverse("edit_profile")), "публичное имя пользователя")

    def test_unverified_telegram_responses_never_attach(self):
        for claims in ({"aud": "other"}, {"exp": 1}, {"iss": "other"}):
            with self.subTest(claims=claims):
                self.telegram(claims)
                self.assertFalse(self.member.linked_accounts.exists())
        self.telegram(sign_with_other_key=True)
        self.assertFalse(self.member.linked_accounts.exists())

    def test_preexisting_telegram_request_still_requires_its_nonce(self):
        for claims in ({}, {"nonce": "different"}, {"nonce": "requested"}):
            with self.subTest(claims=claims):
                params = self.start("telegram")
                session = self.client.session
                session["telegram_link"]["nonce"] = "requested"
                session.save()
                self.telegram(claims, params=params)
                self.assertEqual(self.member.linked_accounts.exists(), claims.get("nonce") == "requested")

    def test_telegram_callback_failure_shows_at_button_and_logs_only_category(self):
        params = self.start("telegram")
        with patch.object(providers, "read_json", side_effect=TimeoutError("private upstream text")), self.assertLogs(
            "club.connections", level="WARNING",
        ) as logs:
            page = self.client.get(reverse("telegram_callback"), {"state": params["state"], "code": "private-code"}, follow=True)
        row = page.content.decode().split('id="service-telegram">', 1)[1].split("</article>", 1)[0]
        self.assertIn("Не удалось подтвердить аккаунт Telegram", row)
        self.assertContains(page, "Не удалось подтвердить аккаунт Telegram", count=1)
        self.assertIn("Привязать Telegram", row)
        self.assertFalse(self.member.linked_accounts.exists())
        self.assertIn("error=TimeoutError", logs.output[0])
        self.assertNotIn("private", logs.output[0])

    def test_imported_profile_combines_sources_and_updates_after_disconnect(self):
        self.member.linked_accounts.create(provider="hh", external_id="11", details={
            "name": "Анна Ли", "skills": ["Python"], "months": 0, "education": ["МАИ"],
        })
        self.member.linked_accounts.create(provider="github", external_id="12", details={"name": "Анна Ли", "repos": 3})
        result = self.client.get(reverse("edit_profile"))
        fields = {field["key"]: field for field in result.context["imported_fields"]}
        self.assertEqual(len(fields["name"]["values"]), 1)
        self.assertCountEqual(fields["name"]["values"][0]["sources"], ["GitHub", "hh.ru"])
        self.assertContains(result, "0 мес.")
        self.assertContains(result, "МАИ")
        self.client.post(reverse("hh_disconnect"))
        result = self.client.get(reverse("edit_profile"))
        self.assertNotIn("skills", [field["key"] for field in result.context["imported_fields"]])
        self.assertContains(result, "Анна Ли")
        self.assertNotContains(result, "Рост и вес")
        self.assertEqual(self.client.get("/account/measurements/").status_code, 404)

    def test_manual_links_work_without_provider_credentials(self):
        form = {"name": "Тест", "study_group": "М8О-103БВ-26", "skills": [Skill.objects.first().pk],
                "github_url": "https://github.com/example", "telegram_username": "example"}
        url = reverse("edit_profile")
        response = self.client.post(url, {**form, "hh_url": "https://example.com/resume/abc"})
        self.assertTrue(response.context["form"].has_error("hh_url"))
        self.client.post(reverse("telegram_visibility"), {"visible": "1"})
        self.client.post(url, {**form, "hh_url": "https://hh.ru/resume/abc?from=share"})
        profile = Profile.objects.get(member=self.member)
        page = self.client.get(reverse("person", args=[profile.pk]))
        for provider_url in ["https://hh.ru/resume/abc", "https://github.com/example", "https://t.me/example"]:
            self.assertContains(page, f'href="{provider_url}"')
        self.assertFalse(self.member.linked_accounts.exists())

    def test_admin_can_open_profile_with_linked_accounts(self):
        profile = self.profile()
        self.member.linked_accounts.create(provider="telegram", external_id="32", url="https://t.me/member")
        admin = get_user_model().objects.create_superuser("club-admin", password="example-admin-password")
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("admin:club_profile_change", args=[profile.pk])), profile.name)

    def test_settings_are_private_and_public_preview_matches_visitor(self):
        profile = self.profile()
        links = {"github": "https://github.com/student", "hh": "https://hh.ru/resume/abc", "telegram": "https://t.me/student"}
        for provider, url in links.items():
            self.member.linked_accounts.create(provider=provider, external_id="11", url=url, details={"bio": "Личные сведения"})
        self.member.emails.create(address="private@example.org", kind="personal")
        self.client.post(reverse("telegram_visibility"), {"visible": "1"})
        viewer = Membership.objects.create(user=get_user_model().objects.create_user("other-viewer"), is_active=True)
        visitor = self.client_class()
        visitor.force_login(viewer.user)
        for provider in links:
            self.client.post(reverse(provider + "_visibility"), {"visible": "0", "member": viewer.pk})
            preview = self.client.get(reverse("person", args=[profile.pk]))
            public = visitor.get(reverse("person", args=[profile.pk]))
            settings = self.client.get(reverse("account_settings"))
            editor = self.client.get(reverse("edit_profile"), {"section": "settings"})
            for page in (preview, public):
                self.assertNotContains(page, links[provider])
                for text in ("Личные сведения", "private@example.org", "Редактировать профиль", "Привязанные аккаунты"):
                    self.assertNotContains(page, text)
                for other, url in links.items():
                    if other != provider:
                        identity = page.content.decode().split('<div class="identity">')[1].split('<div class="tags">')[0]
                        self.assertIn(f'href="{url}"', identity)
            self.assertContains(editor, links[provider])
            self.assertContains(editor, "Личные сведения")
            self.assertNotContains(settings, 'id="connections"')
            self.assertNotContains(settings, "Личные сведения")
            self.assertContains(settings, "private@example.org")
            self.client.post(reverse(provider + "_visibility"), {"visible": "1"})
            self.assertContains(visitor.get(reverse("person", args=[profile.pk])), links[provider])
        viewer.refresh_from_db()
        self.assertTrue(viewer.show_github)
        self.assertFalse(viewer.show_telegram)

    def test_editor_only_shows_own_services_and_links_controls_to_the_right_form(self):
        editor_url = reverse("edit_profile") + "?section=settings"
        editor = self.client.get(editor_url)
        for key, field in (("github", "github_url"), ("hh", "hh_url"), ("telegram", "telegram_username")):
            self.assertContains(editor, f'id="service-{key}"')
            self.assertEqual(editor.context["form"][field].field.widget.attrs["form"], "editor-form")
            response = self.client.post(reverse(key + "_visibility"), {"visible": "1"})
            self.assertRedirects(response, editor_url + "#service-" + key)
            response = self.client.post(reverse(key + "_visibility"), {"visible": "0"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual(response.json(), {"visible": False})
        self.assertFalse(Profile.objects.filter(member=self.member).exists())
        self.assertContains(editor, 'form="editor-form" type="submit"')
        self.assertNotContains(self.client.get(reverse("account_settings")), 'id="connections"')
        self.member.linked_accounts.create(provider="github", external_id="456", url="https://github.com/club",
                                           details={"bio": "Импорт для владельца"})
        other = get_user_model().objects.create_user("second")
        Membership.objects.create(user=other, is_active=True)
        self.client.force_login(other)
        self.assertNotContains(self.client.get(editor_url), "Импорт для владельца")

    def test_manual_links_respect_pre_profile_preferences_and_refresh(self):
        self.assertContains(self.client.get(reverse("account")), "Заполнить профиль")
        for provider in ("github", "hh"):
            url = reverse(provider + "_visibility")
            self.assertEqual(self.client.get(url).status_code, 405)
            self.assertEqual(self.client.post(url, {"visible": "bad"}).status_code, 400)
            self.client.post(url, {"visible": "0"})
        profile = self.profile()
        profile.github_url = "https://github.com/manual"
        profile.hh_url = "https://hh.ru/resume/abb"
        profile.save()
        preview = reverse("person", args=[profile.pk])
        self.assertNotContains(self.client.get(preview), profile.github_url)
        self.assertNotContains(self.client.get(preview), profile.hh_url)
        self.member.linked_accounts.create(provider="github", external_id="88", url="https://github.com/verified")
        self.assertNotContains(self.client.get(preview), "https://github.com/verified")
        self.client.post(reverse("github_disconnect"))
        self.assertNotContains(self.client.get(preview), profile.github_url)
        self.client.post(reverse("github_visibility"), {"visible": "1"})
        self.assertContains(self.client.get(preview), profile.github_url)
