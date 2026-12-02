from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import EmailCode, GroupDirectoryEntry, LinkedAccount, Membership, Profile, VerifiedEmail
from .test_accounts import latest_code


@override_settings(QUEUE_EMAIL=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   GITHUB_CLIENT_ID="test", GITHUB_CLIENT_SECRET="test",
                   TELEGRAM_CLIENT_ID="test", TELEGRAM_CLIENT_SECRET="test")
class RegistrationTests(TestCase):
    mai = "new@mai.education"
    personal = "personal@example.org"
    password = "a local test password 2026"
    student = {"first_name": "Анна", "last_name": "Ли", "course": "1", "group": "М8О-103БВ-26"}

    def verify_mai(self):
        self.assertRedirects(self.client.post(reverse("register"), {"email": self.mai}), reverse("login_code"))
        self.assertRedirects(self.client.post(reverse("login_code"), {"code": latest_code()}), reverse("registration_method"))
        return Membership.objects.get()

    def verify_personal(self):
        member = self.verify_mai()
        self.assertRedirects(self.client.post(reverse("registration_method"), {
            "email": self.personal, "password": self.password,
        }), reverse("registration_email"))
        self.assertFalse(member.emails.filter(kind="personal").exists())
        self.assertFalse(member.user.has_usable_password())
        self.assertRedirects(self.client.post(reverse("registration_email"), {"code": latest_code()}), reverse("registration_profile"))
        return member

    def start_oauth(self, provider, intent):
        response = self.client.post(reverse(provider + "_" + intent))
        return parse_qs(urlsplit(response.url).query)["state"][0]

    def test_primary_verification_required_for_all_methods(self):
        for route in ("registration_method", "registration_email", "github_register", "telegram_register", "registration_profile"):
            self.assertRedirects(self.client.post(reverse(route), self.student), reverse("register"))
        self.assertContains(self.client.post(reverse("register"), {"email": self.personal}), "Введите адрес @mai.education")
        self.assertFalse(Membership.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_login_selects_method_from_email_on_server(self):
        response = self.client.post(reverse("login"), {"email": "reader@gmail.com"})
        self.assertContains(response, "Введите пароль или выберите вход по коду.")
        self.assertTrue(response.context["personal"])
        self.assertFalse(EmailCode.objects.exists())
        response = self.client.post(reverse("login"), {"email": self.mai.upper(), "use_code": "1"})
        self.assertRedirects(response, reverse("login_code"))
        self.assertEqual(mail.outbox[-1].to, [self.mai])

    def test_personal_password_and_mai_code_resume_same_member(self):
        member = self.verify_personal()
        self.client = Client()
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        self.client.post(reverse("register"), {"email": self.mai})
        self.assertRedirects(self.client.post(reverse("login_code"), {"code": latest_code()}), reverse("registration_profile"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.post(reverse("registration_profile"), self.student), reverse("home"))
        profile = Profile.objects.get(member=member)
        self.assertEqual((profile.name, profile.study_year, profile.study_group), ("Анна Ли", 1, self.student["group"]))
        self.assertContains(self.client.get(reverse("directory")), self.student["group"])
        self.assertEqual(self.client.get(reverse("home")).context["sky"]["people"][0]["group"], self.student["group"])
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("password_login"), {"email": self.personal.upper(), "password": self.password}),
                             reverse("home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), member.user_id)

    def test_password_validation_throttle_and_recovery(self):
        member = self.verify_personal()
        self.client.post(reverse("registration_profile"), self.student)
        self.client.logout()
        for _ in range(8):
            self.assertContains(self.client.post(reverse("password_login"), {"email": self.personal, "password": "wrong"}),
                                "Неверная почта или пароль")
        self.assertContains(self.client.post(reverse("password_login"), {"email": self.personal, "password": self.password}),
                            "Слишком много попыток")
        for address in ("unknown@example.org", self.mai):
            self.client.post(reverse("reset_start"), {"email": address})
            self.assertEqual(len(mail.outbox), 2)
        self.client.post(reverse("reset_start"), {"email": self.personal})
        otp = latest_code()
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        self.assertRedirects(self.client.post(reverse("reset_code"), {"code": otp}), reverse("reset_finish"))
        values = {"new_password1": "123", "new_password2": "123"}
        self.assertTrue(self.client.post(reverse("reset_finish"), values).context["form"].errors)
        new_password = "A replacement password from the test"
        self.assertRedirects(self.client.post(reverse("reset_finish"), {
            "new_password1": new_password, "new_password2": new_password,
        }), reverse("login"))
        member.user.refresh_from_db()
        self.assertTrue(member.user.check_password(new_password))
        self.assertFalse(member.user.check_password(self.password))
        self.assertRedirects(self.client.post(reverse("login"), {"email": self.personal, "password": new_password}), reverse("home"))

    def test_personal_validation_and_occupied_address(self):
        member = self.verify_mai()
        form = self.client.post(reverse("registration_method"), {"email": self.mai, "password": "123"}).context["form"]
        self.assertEqual(set(form.errors), {"email", "password"})
        other = Membership.objects.create(user=get_user_model().objects.create_user("other"), is_active=True)
        VerifiedEmail.objects.create(member=other, address=self.personal, kind="personal")
        self.client.post(reverse("registration_method"), {"email": self.personal, "password": self.password})
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.post(reverse("registration_email"), {"code": "123456"}), "Код неверен")
        member.refresh_from_db()
        self.assertEqual(member.registration_step, Membership.Step.METHOD)

    def test_replaced_personal_email_revokes_pending_recovery_and_password_login(self):
        member = self.verify_personal()
        self.client.post(reverse("registration_profile"), self.student)
        recovery = Client()
        recovery.post(reverse("reset_start"), {"email": self.personal})
        otp = latest_code()
        self.assertRedirects(recovery.post(reverse("reset_code"), {"code": otp}), reverse("reset_finish"))
        self.client.post(reverse("backup_start"), {"email": "new@example.org"})
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        self.client.post(reverse("backup_reauth"), {"code": latest_code()})
        self.client.post(reverse("backup_code"), {"code": latest_code()})
        new_password = "replacement password for changed address"
        self.assertContains(recovery.post(reverse("reset_finish"), {
            "new_password1": new_password, "new_password2": new_password,
        }, follow=True), "Код неверен")
        self.assertContains(recovery.post(reverse("password_login"), {"email": self.personal, "password": self.password}),
                            "Неверная почта")
        self.assertRedirects(recovery.post(reverse("password_login"), {"email": "new@example.org", "password": self.password}),
                             reverse("home"))
        self.assertEqual(int(recovery.session["_auth_user_id"]), member.user_id)

    def test_course_validation_and_missing_group(self):
        member = self.verify_personal()
        page = reverse("registration_profile")
        for invalid in ({"course": "2"}, {"group": "М8О-999БВ-26"}, {"course": "5"}):
            self.assertTrue(self.client.post(page, {**self.student, **invalid}).context["form"].errors)
        self.assertFalse(Profile.objects.exists())
        self.client.post(page, {"report_missing": "1", "missing-course": "1", "missing-code": "М8О-199БВ-26"})
        self.assertContains(self.client.get(page), "Запрос на проверке")
        self.assertFalse(GroupDirectoryEntry.objects.filter(code="М8О-199БВ-26").exists())
        member.refresh_from_db()
        self.assertIn("М8О-199БВ-26", member.requested_group)
        self.assertEqual(member.registration_step, Membership.Step.PROFILE)

    def test_provider_failure_cancel_conflict_and_replay(self):
        member = self.verify_mai()
        other = Membership.objects.create(user=get_user_model().objects.create_user("other"), is_active=True)
        for provider in ("telegram", "github"):
            callback = reverse(provider + "_callback")
            state = self.start_oauth(provider, "register")
            self.assertRedirects(self.client.get(callback, {"state": state, "error": "access_denied"}), reverse("registration_method"))
            with patch("club.providers." + provider + "_identity", side_effect=TimeoutError()):
                self.assertRedirects(self.client.get(callback, {"state": self.start_oauth(provider, "register"), "code": "test"}),
                                     reverse("registration_method"))
            account = LinkedAccount.objects.create(member=other, provider=provider, external_id="123")
            state = self.start_oauth(provider, "register")
            with patch("club.providers." + provider + "_identity", return_value={"external_id": "123"}) as fetch:
                for _ in range(2):
                    self.assertRedirects(self.client.get(callback, {"code": "test", "state": state}), reverse("registration_method"))
                fetch.assert_called_once()
            account.refresh_from_db()
            self.assertEqual(account.member_id, other.pk)
        self.assertEqual(self.client.session["registration_member"], member.pk)
        self.assertFalse(member.linked_accounts.exists())

    def test_provider_login_uses_linked_id_and_enforces_account_status(self):
        member = Membership.objects.create(user=get_user_model().objects.create_user("student", email=self.mai), is_active=True)
        for provider in ("telegram", "github"):
            LinkedAccount.objects.create(member=member, provider=provider, external_id="known", username="student")
            for enabled, external_id in ((True, "unknown"), (False, "known"), (True, "known")):
                member.is_active = enabled
                member.save(update_fields=["is_active"])
                with patch("club.providers." + provider + "_identity", return_value={
                    "external_id": external_id, "username": "student", "details": {"name": "student", "email": self.mai},
                }):
                    state = self.start_oauth(provider, "login")
                    response = self.client.get(reverse(provider + "_callback"), {"code": "test", "state": state})
                if enabled and external_id == "known":
                    self.assertRedirects(response, reverse("complete_profile"))
                    self.assertEqual(int(self.client.session["_auth_user_id"]), member.user_id)
                    self.client.logout()
                else:
                    self.assertRedirects(response, reverse("login"))
                    self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(Membership.objects.count(), 1)

    def test_welcome_reads_current_links_once_on_map(self):
        member = self.verify_personal()
        self.client.post(reverse("registration_profile"), self.student)
        member.linked_accounts.create(provider="hh", external_id="hh")
        member.linked_accounts.create(provider="telegram", external_id="tg")
        self.client.get(reverse("directory"))
        welcome = self.client.get(reverse("home"))
        self.assertContains(welcome, "Добро пожаловать на карту!", count=1)
        self.assertEqual(welcome.context["welcome_services"], ["GitHub"])
        self.assertNotContains(self.client.get(reverse("home")), "Добро пожаловать на карту!")
