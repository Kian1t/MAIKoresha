import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.apps import apps
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.views.debug import ExceptionReporter

from .email_codes import LIFETIME, deliver_next, expire_registration_passwords, fingerprint
from .models import EmailCode, MailDelivery, Membership, PasswordLoginAttempt, Profile, VerifiedEmail
from .passwords import reserve_attempt
from .test_accounts import latest_code


@override_settings(QUEUE_EMAIL=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordTests(TestCase):
    personal = "long-personal-address@example.org"
    mai = "alumni@mai.education"
    old = "old-pass"
    phrase = "  В полночь над рекой летят три совы 🦉  "

    def setUp(self):
        self.user = get_user_model().objects.create_user("alumni", email=self.mai)
        self.member = Membership.objects.create(user=self.user, is_active=True)
        VerifiedEmail.objects.create(member=self.member, kind="mai", address=self.mai)
        VerifiedEmail.objects.create(member=self.member, kind="personal", address=self.personal)

    def post(self, name, data, client=None, **options):
        return (client or self.client).post(reverse(name), data, **options)

    def password_login(self, value, client=None):
        return self.post("login", {"email": self.personal, "password": value}, client)

    def test_mai_password_and_explicit_code_use_same_account(self):
        self.user.set_password(self.phrase)
        self.user.save()
        response = self.post("login", {"email": self.mai.upper(), "password": self.phrase, "auth_method": "password"})
        self.assertRedirects(response, reverse("complete_profile"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.assertFalse(EmailCode.objects.exists())
        self.client.logout()
        response = self.post("login", {"email": self.mai, "password": "wrong", "auth_method": "password"})
        self.assertTrue(response.context["form"].errors)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(EmailCode.objects.exists())
        self.assertRedirects(self.post("login", {"email": self.mai, "use_code": "1"}), reverse("login_code"))
        self.assertEqual(mail.outbox[-1].to, [self.mai])

    def test_mai_password_cannot_bypass_disabled_membership(self):
        self.user.set_password(self.phrase)
        self.user.save()
        self.member.is_active = False
        self.member.save()
        response = self.post("login", {"email": self.mai, "password": self.phrase})
        self.assertTrue(response.context["form"].errors)
        self.assertNotIn("_auth_user_id", self.client.session)

    def new_values(self, value=None):
        return dict.fromkeys(("new_password1", "new_password2"), self.phrase if value is None else value)

    def begin_reset(self):
        self.assertRedirects(self.post("reset_start", {"email": self.personal}), reverse("reset_code"))
        return latest_code()

    def approve_reset(self):
        otp = self.begin_reset()
        self.assertRedirects(self.post("reset_code", {"code": otp}), reverse("reset_finish"))
        return EmailCode.objects.get(pk=self.client.session["reset_code"]), otp

    def test_legacy_password_and_hash_upgrade(self):
        self.user.password = make_password(self.old, hasher="pbkdf2_sha256")
        self.user.save(update_fields=["password"])
        self.assertRedirects(self.password_login(self.old), reverse("complete_profile"))
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))
        self.user.refresh_from_db()
        self.assertTrue(self.user.password.startswith("argon2$argon2id$"))
        self.assertTrue(self.user.check_password(self.old))

    def test_failed_passwords_match_and_are_not_echoed_or_persisted(self):
        message = ["Неверная почта или пароль."]
        for address, password in (("absent@example.org", None), (self.personal, None), (self.personal, self.old)):
            self.user.set_password(password)
            self.user.save()
            response = self.post("login", {"email": address, "password": self.phrase})
            self.assertEqual(list(response.context["form"].non_field_errors()), message)
            self.assertContains(response, f'value="{address}"')
            self.assertNotContains(response, self.phrase)
            self.assertNotIn(self.phrase, repr(dict(self.client.session)))
            self.assertNotIn(self.phrase, str(response.cookies))
            self.assertIn("no-store", response.headers["Cache-Control"])

    def test_common_similarity_unicode_and_length_boundaries(self):
        for value, error in (("aB?" * 4 + "xZ", "password_too_short"), ("аб🌒 " * 64 + "!", "password_too_long"),
                             ("qwerty123456789", "password_too_common"), (self.personal, "password_too_similar")):
            with self.subTest(error=error):
                with self.assertRaises(ValidationError) as caught:
                    validate_password(value, self.user)
                self.assertIn(error, [e.code for e in caught.exception.error_list])
        for accepted in ("aB?" * 5, "аб🌒 " * 64, self.phrase):
            validate_password(accepted, self.user)
        name = "Александра Серова"
        Profile.objects.create(member=self.member, name=name)
        with self.assertRaises(ValidationError):
            validate_password(name, self.user)

    def test_reset_invalidates_sessions_and_old_password_and_notifies(self):
        self.user.set_password(self.old)
        self.user.save()
        other = Client()
        self.assertRedirects(self.password_login(self.old, other), reverse("complete_profile"))
        challenge, otp = self.approve_reset()
        inflight = Client()
        stale = inflight.session
        stale.update(dict(self.client.session))
        stale.save()
        self.assertNotIn(otp, dict(self.client.session).values())
        self.assertTrue(EmailCode.objects.get(pk=challenge.pk).digest)
        self.assertTrue(self.post("reset_finish", {**self.new_values(), "new_password2": "different"}).context["form"].errors)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.post("reset_finish", self.new_values()), reverse("login"))
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        self.assertIn("пароль изменён", mail.outbox[-1].subject)
        self.assertNotRegex(mail.outbox[-1].body, r"\d{6}")
        self.assertNotIn(self.phrase, mail.outbox[-1].body)
        self.assertEqual(EmailCode.objects.get(pk=challenge.pk).digest, "")
        self.assertRedirects(self.post("reset_finish", self.new_values("Другая попытка сменить пароль"), inflight), reverse("reset_code"))
        self.assertContains(self.post("reset_code", {"code": otp}, inflight), "Код неверен")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(other.get(reverse("account")).status_code, 302)
        self.assertTrue(self.password_login(self.old).context["form"].errors)
        self.assertTrue(self.password_login(self.phrase.strip()).context["form"].errors)
        self.assertRedirects(self.password_login(self.phrase), reverse("complete_profile"))

    def test_reset_eligibility_and_session_and_purpose(self):
        other = Client()
        self.member.is_active = False
        self.member.save()
        for address in ("absent@example.org", self.mai, self.personal, self.personal):
            self.assertRedirects(self.post("reset_start", {"email": address}), reverse("reset_code"))
            self.assertContains(self.client.get(reverse("reset_code")), "Если личная почта")
        self.assertEqual(len(mail.outbox), 0)
        self.member.is_active = True
        self.member.save()
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        otp = self.begin_reset()
        self.assertRedirects(self.post("reset_code", {"code": otp}, other), reverse("reset_start"))
        self.assertRedirects(self.post("reset_finish", self.new_values(), other), reverse("reset_code"), fetch_redirect_response=False)
        self.post("login", {"email": self.personal, "use_code": "1"})
        # A session containing a login challenge ID cannot use it for recovery.
        session = self.client.session
        session["reset_code"] = session["login_code"]
        session.save()
        self.assertContains(self.post("reset_code", {"code": latest_code()}), "Код неверен")
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    def test_resend_expiry_guess_limit_and_code_reuse(self):
        old, otp = self.approve_reset()
        EmailCode.objects.filter(pk=old.pk).update(created=timezone.now() - timedelta(minutes=2))
        self.post("reset_code", {"resend": 1})
        old.refresh_from_db()
        self.assertEqual(old.digest, "")
        self.assertNotIn("reset_proof", self.client.session)
        new = EmailCode.objects.get(pk=self.client.session["reset_code"])
        fresh = latest_code()
        wrong = f"{(int(fresh) + 1) % 1000000:06d}"
        for _ in range(5):
            self.post("reset_code", {"code": wrong})
        self.assertContains(self.post("reset_code", {"code": fresh}), "Код неверен")
        new.refresh_from_db()
        self.assertEqual((new.attempts, new.digest), (5, ""))
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        approved, otp = self.approve_reset()
        EmailCode.objects.filter(pk=approved.pk).update(created=timezone.now() - LIFETIME)
        self.assertRedirects(self.post("reset_finish", self.new_values()), reverse("reset_code"))
        self.assertContains(self.post("reset_code", {"code": otp}), "Код неверен")
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    def test_change_password_with_current_password_and_keep_only_current_session(self):
        self.user.set_password(self.old)
        self.user.save()
        self.client.force_login(self.user)
        other = Client()
        other.force_login(self.user)
        url = reverse("change_password")
        self.assertContains(self.client.get(reverse("account")), url)
        self.assertTrue(self.post("change_password", {"old_password": "wrong", **self.new_values()}).context["form"].errors)
        self.assertTrue(self.post("change_password", {"old_password": self.old, **self.new_values("short")}).context["form"].errors)
        self.assertRedirects(self.post("change_password", {"old_password": self.old, **self.new_values()}), reverse("account_settings"))
        self.assertEqual(self.client.get(reverse("account")).status_code, 200)
        self.assertEqual(other.get(reverse("account")).status_code, 302)
        self.assertRedirects(self.password_login(self.phrase, other), reverse("complete_profile"))

    def test_mail_only_member_can_set_password_after_verified_email_code(self):
        self.post("login", {"email": self.personal.upper(), "use_code": 1})
        self.assertRedirects(self.post("login_code", {"code": latest_code()}), reverse("complete_profile"))
        self.assertContains(self.client.get(reverse("change_password")), self.personal)
        self.post("change_password", {"email": "different@example.org", **self.new_values()})
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        self.assertFalse(self.user.has_usable_password())
        self.post("reset_code", {"code": latest_code()})
        self.assertRedirects(self.post("reset_finish", self.new_values()), reverse("login"))
        self.assertRedirects(self.password_login(self.phrase), reverse("complete_profile"))

    @override_settings(QUEUE_EMAIL=True)
    def test_reset_write_and_delivery_job_commit_together(self):
        with self.settings(QUEUE_EMAIL=False):
            challenge, otp = self.approve_reset()
        with patch("club.passwords.notify_password_change", side_effect=RuntimeError("test transaction")):
            with self.assertRaises(RuntimeError):
                self.post("reset_finish", self.new_values())
        challenge.refresh_from_db()
        self.user.refresh_from_db()
        self.assertTrue(challenge.digest)
        self.assertFalse(self.user.has_usable_password())
        self.assertRedirects(self.post("reset_finish", self.new_values()), reverse("login"))
        self.assertEqual(MailDelivery.objects.count(), 1)
        self.assertTrue(deliver_next())
        self.assertNotIn(otp, mail.outbox[-1].body)
        self.assertNotIn(self.phrase, mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        self.assertFalse(deliver_next())

    def test_recovery_address_requires_fresh_proof_and_revokes_previously_issued_codes(self):
        self.client.force_login(self.user)
        target = "replacement@example.org"
        self.assertRedirects(self.post("backup_start", {"email": target}), reverse("backup_reauth"))
        self.assertEqual(mail.outbox[-1].to, [self.personal])
        otp = latest_code()
        self.assertRedirects(self.post("backup_code", {"code": otp}), reverse("account_settings"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertRedirects(self.post("backup_reauth", {"code": otp}), reverse("backup_code"))
        self.assertEqual(mail.outbox[-1].to, [target])
        session = self.client.session
        session["backup_until"] = timezone.now().timestamp() - 1
        session.save()
        self.assertRedirects(self.post("backup_code", {"code": latest_code()}), reverse("account_settings"))
        self.assertTrue(self.member.emails.filter(address=self.personal).exists())
        self.assertFalse(self.member.emails.filter(address=target).exists())

    def test_throttle_precedes_hashing_for_both_keys(self):
        for n, (address, source) in enumerate(((self.personal, "other"), ("other@example.org", "127.0.0.1"))):
            PasswordLoginAttempt.objects.all().delete()
            for _ in range(60 if n else 8):
                reserve_attempt(address if not n else f"{_}@example.org", source)
            with patch("club.passwords.check_password") as verify, patch("club.passwords.make_password") as encode:
                self.assertContains(self.password_login(self.phrase), "Слишком много попыток")
                verify.assert_not_called()
                encode.assert_not_called()

    @override_settings(DEBUG=False, SECURE_SSL_REDIRECT=True, SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True)
    def test_https_csrf_cookies_and_exception_redaction(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertEqual(browser.get(reverse("login")).url, "https://testserver/login/")
        page = browser.get(reverse("login"), secure=True)
        self.assertTrue(page.cookies["csrftoken"]["secure"])
        self.assertContains(page, 'method="post"')
        self.assertEqual(self.post("login", {"email": self.personal, "password": self.phrase}, browser, secure=True).status_code, 403)
        token = page.cookies["csrftoken"].value
        response = self.post("reset_start", {"email": self.personal, "csrfmiddlewaretoken": token}, browser,
                             secure=True, HTTP_ORIGIN="https://testserver")
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertTrue(response.cookies["sessionid"]["httponly"])
        self.assertNotIn(self.phrase, response.url)

        def capture_report(request, address, form):
            secret_local = form.cleaned_data["password"]
            try:
                raise ValueError("Synthetic hashing failure")
            except ValueError:
                report = ExceptionReporter(request, *sys.exc_info())
                for content in (report.get_traceback_text(), report.get_traceback_html()):
                    self.assertNotIn(secret_local, content)

        with patch("club.passwords.check_credentials", side_effect=capture_report):
            self.post("login", {"email": self.personal, "password": self.phrase, "csrfmiddlewaretoken": token},
                      browser, secure=True, HTTP_ORIGIN="https://testserver")


@override_settings(QUEUE_EMAIL=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PendingPasswordTests(TestCase):
    def test_release_moves_only_live_matching_hashes_and_preserves_sessions(self):
        user = get_user_model().objects.create_user("pending-migration")
        member = Membership.objects.create(user=user, is_active=True, registration_step=Membership.Step.METHOD)
        encoded = make_password("fixture chosen before release", hasher="pbkdf2_sha256")
        cases = []
        for active in (True, False):
            code = EmailCode.objects.create(member=member, purpose="register", digest="live", address="pending@example.org")
            if not active:
                EmailCode.objects.filter(pk=code.pk).update(created=timezone.now() - LIFETIME)
            client = Client()
            session = client.session
            session.update({"registration_password": encoded, "registration_member": member.pk,
                            "register_code": str(code.pk), "keep": "existing"})
            session.save()
            cases.append((active, client, code))
        migration = import_module("club.migrations.0023_emailcode_pending_password")
        migration.move_pending_passwords(apps, SimpleNamespace(connection=connection))
        for active, client, code in cases:
            code.refresh_from_db()
            self.assertEqual(code.pending_password, encoded if active else "")
            self.assertNotIn("registration_password", client.session)
            self.assertEqual(client.session["keep"], "existing")

    def test_hash_is_scoped_to_challenge_and_cleaned_on_resend_cancel_expiry_and_success(self):
        self.client.post(reverse("register"), {"email": "student@mai.education"})
        self.client.post(reverse("login_code"), {"code": latest_code()})
        member = Membership.objects.get()
        credentials = {"email": "private@example.org", "password": "Длинная фраза с пробелами 23"}

        def start():
            self.assertRedirects(self.client.post(reverse("registration_method"), credentials), reverse("registration_email"))
            self.assertNotIn(credentials["password"], repr(dict(self.client.session)))
            self.assertNotIn("registration_password", self.client.session)
            return EmailCode.objects.get(pk=self.client.session["register_code"])

        original = start()
        self.assertTrue(original.pending_password.startswith("argon2$argon2id$"))
        self.assertFalse(member.user.has_usable_password())
        self.assertFalse(member.emails.filter(kind="personal").exists())
        EmailCode.objects.filter(pk=original.pk).update(created=timezone.now() - timedelta(minutes=2))
        self.client.post(reverse("registration_email"), {"resend": 1})
        resent = EmailCode.objects.get(pk=self.client.session["register_code"])
        original.refresh_from_db()
        self.assertEqual((original.digest, original.pending_password), ("", ""))
        self.assertTrue(resent.pending_password)
        self.client.post(reverse("registration_email"), {"cancel": 1})
        resent.refresh_from_db()
        self.assertEqual((resent.digest, resent.pending_password), ("", ""))
        EmailCode.objects.update(created=timezone.now() - timedelta(minutes=2))
        expired = start()
        EmailCode.objects.filter(pk=expired.pk).update(created=timezone.now() - LIFETIME)
        expire_registration_passwords()
        expired.refresh_from_db()
        self.assertEqual((expired.digest, expired.pending_password), ("", ""))
        valid = start()
        self.assertRedirects(self.client.post(reverse("registration_email"), {"code": latest_code()}), reverse("registration_profile"))
        valid.refresh_from_db()
        self.assertEqual((valid.digest, valid.pending_password), ("", ""))
        member.user.refresh_from_db()
        self.assertTrue(member.user.check_password(credentials["password"]))


@skipUnless(connection.vendor == "postgresql", "Independent transactions require PostgreSQL")
class ConcurrentPasswordLimits(SimpleTestCase):
    databases = {"default"}

    def test_last_slot_is_atomic_for_both_address_and_source(self):
        for per_address in (True, False):
            ready = Barrier(2)
            address, source = "concurrent-password@example.org", "192.0.2.52"
            addr_key = fingerprint("club.password.address", address)
            src_key = fingerprint("club.password.source", source)
            rows = PasswordLoginAttempt.objects
            try:
                rows.bulk_create([PasswordLoginAttempt(address_key=addr_key if per_address else str(i), source=src_key)
                                  for i in range(7 if per_address else 59)])

                def reserve(i):
                    try:
                        ready.wait(timeout=10)
                        return bool(reserve_attempt(address if per_address else f"last{i}@example.org",
                                                    source if not per_address else f"192.0.2.{i}"))
                    finally:
                        connections.close_all()

                with ThreadPoolExecutor(2) as pool:
                    self.assertCountEqual(pool.map(reserve, (1, 2)), [True, False])
            finally:
                rows.filter(address_key=addr_key).delete()
                rows.filter(source=src_key).delete()

    @override_settings(QUEUE_EMAIL=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_simultaneous_reset_submissions_commit_only_one_password(self):
        user = get_user_model().objects.create_user("parallel-reset")
        self.addCleanup(user.delete)
        member = Membership.objects.create(user=user, is_active=True)
        address = "parallel-reset@example.org"
        VerifiedEmail.objects.create(member=member, kind="personal", address=address)
        browser = Client()
        browser.post(reverse("reset_start"), {"email": address})
        browser.post(reverse("reset_code"), {"code": latest_code()})
        session = browser.session
        self.addCleanup(session.delete)
        ready = Barrier(2)

        def finish(value):
            try:
                client = Client()
                client.cookies.update(browser.cookies)
                ready.wait(timeout=10)
                response = client.post(reverse("reset_finish"), dict.fromkeys(("new_password1", "new_password2"), value))
                return response.url
            finally:
                connections.close_all()

        values = ("Синий фонарь у причала", "Тихая поляна за озером")
        with ThreadPoolExecutor(2) as pool:
            destinations = list(pool.map(finish, values))
        self.assertCountEqual(destinations, [reverse("login"), reverse("reset_code")])
        user.refresh_from_db()
        self.assertTrue(user.check_password(values[destinations.index(reverse("login"))]))
        self.assertFalse(user.check_password(values[destinations.index(reverse("reset_code"))]))
        self.assertEqual(MailDelivery.objects.filter(challenge__member=member).count(), 0)
        self.assertEqual(EmailCode.objects.filter(member=member, purpose="password_set").count(), 1)
