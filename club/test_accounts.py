import base64
import hashlib
import io
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .email_codes import code_digest
from .models import EmailCode, LinkedAccount, Membership, PilotInvitation, Profile, Project, Skill, VerifiedEmail


def latest_code():
    return re.search(r"\b[0-9]{6}\b", mail.outbox[-1].body).group()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", QUEUE_EMAIL=False)
class AccountTests(TestCase):
    def setUp(self):
        self.mai = "student@mai.education"

    def start(self, address):
        return self.client.post(reverse("login"), {"email": address})

    def finish(self, code):
        return self.client.post(reverse("login_code"), {"code": code})

    def enroll(self):
        self.assertRedirects(self.start(self.mai.upper()), reverse("login_code"))
        self.assertRedirects(self.finish(latest_code()), reverse("home"))
        return Membership.objects.get()

    def link_backup(self, address):
        self.assertRedirects(self.client.post(reverse("backup_start"), {"email": address}), reverse("backup_code"))
        self.assertRedirects(self.client.post(reverse("backup_code"), {"code": latest_code()}), reverse("account_settings"))

    def test_backup_recovers_original_member_and_profile(self):
        member = self.enroll()
        profile = Profile.objects.create(member=member, name="Анна", study_group="8")
        backup = "graduate@example.org"
        self.link_backup(backup)
        self.client.logout()
        self.start(backup)
        self.assertRedirects(self.finish(latest_code()), reverse("home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), member.user_id)
        self.assertContains(self.client.get(reverse("account")), profile.name)
        viewer = get_user_model().objects.create_user("viewer")
        Membership.objects.create(user=viewer, is_active=True)
        self.client.force_login(viewer)
        page = self.client.get(reverse("person", args=[profile.pk]))
        self.assertNotContains(page, backup)
        self.assertNotContains(page, self.mai)

    def test_account_opens_settings_and_preview_is_the_classmates_profile(self):
        member = self.enroll()
        account = reverse("account")
        editor = reverse("edit_profile", query={"section": "settings"})
        general = self.client.get(account)
        self.assertContains(general, "Уведомления о проектах")
        self.assertContains(general, "Почта для входа")
        self.assertContains(general, f'href="{editor}"')
        self.assertNotContains(general, "Как видят одногруппники")
        fields = {"name": "Анна", "study_group": "М8О-103БВ-26", "skills": [Skill.objects.first().pk]}
        self.assertRedirects(self.client.post(editor, fields), editor)
        profile = Profile.objects.get(member=member)
        public_url = reverse("person", args=[profile.pk])
        project = Project.objects.create(owner=profile, title="Карта корпуса")
        job = profile.jobs.create(organization="Лаборатория", role="Программист", start="2024-09-01")
        for route in (account, reverse("account_settings"), editor):
            page = self.client.get(route)
            self.assertContains(page, f'href="{public_url}" target="_blank"')
            self.assertContains(page, "Как видят одногруппники")
            self.assertContains(page, 'aria-controls="settings-search"')
            self.assertContains(page, 'class="account-initials" aria-hidden="true">А</span>')
        private = self.client.get(editor)
        self.assertContains(private, "Привязанные аккаунты")
        self.assertContains(private, reverse("edit_job", args=[job.pk]))
        self.assertNotContains(private, 'id="sign-in-email"')
        self.assertContains(private, f'href="{account}#sign-in-email"')
        self.assertContains(self.client.get(account), f'href="{editor}#avatar"')
        owner_view = self.client.get(public_url)
        for text in (self.mai, "Привязанные аккаунты", "Добавить опыт", "Добавить проект", "Редактировать", "Настройки профиля"):
            self.assertNotContains(owner_view, text)
        classmate = get_user_model().objects.create_user("classmate")
        Membership.objects.create(user=classmate, is_active=True)
        self.client.force_login(classmate)
        classmate_view = self.client.get(public_url)
        self.assertContains(classmate_view, project.title)
        self.assertContains(classmate_view, job.organization)
        self.assertHTMLEqual(owner_view.content.decode().split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1],
                             classmate_view.content.decode().split("<main", 1)[1].split("</main>", 1)[0].split(">", 1)[1])

    def test_replacement_keeps_old_backup_until_confirmed_and_revokes_pending_login(self):
        member = self.enroll()
        self.link_backup("old@example.org")
        self.client.post(reverse("backup_start"), {"email": "new@example.org"})
        replacement = latest_code()
        self.assertTrue(member.emails.filter(address="old@example.org").exists())
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        other = Client()
        other.post(reverse("login"), {"email": "old@example.org"})
        previous = latest_code()
        self.client.post(reverse("backup_code"), {"code": replacement})
        self.assertContains(other.post(reverse("login_code"), {"code": previous}), "больше не действует")
        self.assertNotIn("_auth_user_id", other.session)
        self.assertFalse(member.emails.filter(address="old@example.org").exists())

    def test_expiry_attempts_cooldown_and_resend(self):
        self.start(self.mai)
        code = latest_code()
        result = self.client.post(reverse("login_code"), {"resend": "1"}, follow=True)
        self.assertContains(result, "Подождите")
        self.assertEqual(len(mail.outbox), 1)
        wrong = f"{(int(code) + 1) % 1000000:06d}"
        for _ in range(5):
            self.finish(wrong)
        self.finish(code)
        self.assertFalse(Membership.objects.exists())
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.client.post(reverse("login_code"), {"resend": "1"})
        self.assertEqual(len(mail.outbox), 2)
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=11))
        self.finish(latest_code())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_codes_are_bound_to_browser_and_single_use(self):
        self.start(self.mai)
        code = latest_code()
        other = Client()
        other.post(reverse("login_code"), {"code": code})
        self.assertNotIn("_auth_user_id", other.session)
        key = self.client.session["login_code"]
        self.finish(code)
        other_session = other.session
        other_session["login_code"] = key
        other_session.save()
        other.post(reverse("login_code"), {"code": code})
        self.assertNotIn("_auth_user_id", other.session)

    def test_mai_registration_without_invitation_requires_correct_code(self):
        self.assertNotContains(self.client.get(reverse("login")), "из приглашения")
        self.assertFalse(PilotInvitation.objects.exists())
        self.assertRedirects(self.start(self.mai.upper()), reverse("login_code"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.mai])
        code = latest_code()
        self.assertContains(self.finish(f"{(int(code) + 1) % 1000000:06d}"), "Код неверен")
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(Membership.objects.exists())
        self.assertFalse(VerifiedEmail.objects.exists())
        self.assertRedirects(self.finish(code), reverse("home"))
        member = Membership.objects.get(is_active=True)
        self.assertTrue(member.emails.filter(kind="mai", address=self.mai).exists())
        self.assertEqual(int(self.client.session["_auth_user_id"]), member.user_id)

    def test_new_email_outside_mai_cannot_register_at_either_step(self):
        for address in ("outside@example.org", "outside@sub.mai.education"):
            with self.subTest(address=address):
                self.assertRedirects(self.start(address), reverse("login_code"))
                self.assertEqual(len(mail.outbox), 0)
                challenge = EmailCode.objects.get(address=address)
                self.assertEqual(challenge.digest, "")
                # Exercise the domain check even if a challenge already has a valid digest.
                code = "123456"
                challenge.digest = code_digest(challenge, code)
                challenge.save(update_fields=["digest"])
                self.assertContains(self.finish(code), "Код неверен")
        self.assertFalse(get_user_model().objects.exists())

    def test_blocked_membership_cannot_use_either_email(self):
        member = self.enroll()
        self.link_backup("backup@example.org")
        pending = Client()
        pending.post(reverse("login"), {"email": "backup@example.org"})
        pending_code = latest_code()
        member.is_active = False
        member.save()
        self.assertContains(pending.post(reverse("login_code"), {"code": pending_code}), "Код неверен")
        self.assertNotIn("_auth_user_id", pending.session)
        self.assertEqual(self.client.get(reverse("account")).status_code, 403)
        self.client.logout()
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.start(self.mai)
        self.start("backup@example.org")
        self.assertEqual(len(mail.outbox), 3)

    def test_personal_email_conflict_and_school_address_rejected(self):
        member = self.enroll()
        someone = Membership.objects.create(user=get_user_model().objects.create_user("someone"), is_active=True)
        VerifiedEmail.objects.create(member=someone, kind="personal", address="taken@example.org")
        result = self.client.post(reverse("backup_start"), {"email": self.mai})
        self.assertContains(result, "за пределами")
        self.client.post(reverse("backup_start"), {"email": "taken@example.org"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(member.emails.filter(kind="personal").exists())

    def test_admin_can_issue_invites_and_suspend_members(self):
        member = self.enroll()
        self.assertRedirects(self.client.get(reverse("admin:index")), "/admin/login/?next=/admin/", fetch_redirect_response=False)
        admin = get_user_model().objects.create_superuser("owner", password="testing-admin-access")
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("admin:index")), "Управление клубом")
        self.client.post(reverse("admin:club_pilotinvitation_add"), {"email": "Friend@MAI.Education", "_save": "1"})
        self.assertTrue(PilotInvitation.objects.filter(email="friend@mai.education").exists())
        self.client.post(reverse("admin:club_membership_change", args=[member.pk]), {"_save": "1"})
        member.refresh_from_db()
        self.assertFalse(member.is_active)


@override_settings(GITHUB_CLIENT_ID="test-id", GITHUB_CLIENT_SECRET="test-secret")
class GitHubTests(TestCase):
    def setUp(self):
        self.member = Membership.objects.create(user=get_user_model().objects.create_user("student"), is_active=True)
        self.client.force_login(self.member.user)

    def start(self):
        response = self.client.post(reverse("github_connect"))
        params = parse_qs(urlsplit(response.url).query, keep_blank_values=True)
        self.assertEqual(params["scope"], [""])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        return params["state"][0]

    def callback(self, state, **extra):
        return self.client.get(reverse("github_callback"), {"state": state, "code": "test-code", **extra})

    @patch("club.providers.github_identity", return_value={
        "external_id": "123", "username": "student-gh", "url": "https://github.com/student-gh", "details": {},
    })
    def test_link_shows_on_profile_and_unlinks(self, fetch):
        profile = Profile.objects.create(member=self.member, name="Участник", study_group="8")
        state = self.start()
        self.assertRedirects(self.callback(state), reverse("edit_profile") + "?section=settings#service-github")
        self.assertContains(self.client.get(reverse("person", args=[profile.pk])), "https://github.com/student-gh")
        self.callback(state)
        self.assertEqual(fetch.call_count, 1)
        self.client.post(reverse("github_disconnect"))
        self.assertFalse(LinkedAccount.objects.exists())

    @patch("club.providers.github_identity")
    def test_wrong_state_expiry_and_cancel_do_not_contact_github(self, fetch):
        self.start()
        self.callback("wrong")
        state = self.start()
        session = self.client.session
        session["github_link"]["started"] = 1
        session.save()
        self.callback(state)
        self.callback(self.start(), error="access_denied")
        fetch.assert_not_called()

    @patch("club.providers.github_identity", return_value={"external_id": "123", "username": "taken"})
    def test_account_cannot_be_taken_from_another_member(self, fetch):
        other = Membership.objects.create(user=get_user_model().objects.create_user("other"), is_active=True)
        LinkedAccount.objects.create(member=other, provider="github", external_id="123", username="taken")
        self.assertRedirects(self.callback(self.start()), reverse("edit_profile") + "?section=settings#service-github")
        self.assertEqual(LinkedAccount.objects.get().member, other)

    @patch("club.providers.urlopen")
    def test_exchange_matches_pkce_and_uses_authenticated_github_identity(self, http):
        result = self.client.post(reverse("github_connect"))
        params = parse_qs(urlsplit(result.url).query)
        http.side_effect = [
            io.BytesIO(b'{"access_token":"test-token"}'),
            io.BytesIO(b'{"id":456,"login":"actual-account","name":"Ada Lovelace","company":"Lab","public_repos":3}'),
        ]
        self.callback(params["state"][0])
        exchange = http.call_args_list[0].args[0]
        data = parse_qs(exchange.data.decode())
        proof = hashlib.sha256(data["code_verifier"][0].encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(proof).decode().rstrip("="), params["code_challenge"][0])
        self.assertEqual(data["redirect_uri"], params["redirect_uri"])
        self.assertEqual(exchange.full_url, "https://github.com/login/oauth/access_token")
        user_request = http.call_args_list[1].args[0]
        self.assertEqual(user_request.full_url, "https://api.github.com/user")
        self.assertEqual(user_request.get_header("Authorization"), "Bearer test-token")
        linked = LinkedAccount.objects.get()
        self.assertEqual(linked.username, "actual-account")
        self.assertEqual(linked.details, {"name": "Ada Lovelace", "company": "Lab", "repos": 3})
