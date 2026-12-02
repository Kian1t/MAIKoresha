import logging
import smtplib
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import EmailCode, MailDelivery, Membership, VerifiedEmail


LIFETIME = timedelta(minutes=10)
COOLDOWN = timedelta(seconds=60)
logger = logging.getLogger(__name__)


class CodeError(Exception):
    pass


def institution_email(address):
    return address.rpartition("@")[2] == settings.MAI_EMAIL_DOMAIN


def fingerprint(key, value):
    return salted_hmac(key, value, algorithm="sha256").hexdigest()


def code_digest(challenge, code):
    return fingerprint("club.mail.code", f"{challenge.pk}:{code}")


def delivery_code(challenge):
    # A separate keyed PRF lets the worker reconstruct the same random challenge's
    # code after a restart. Neither the queue nor a DB backup holds a usable OTP.
    value = int(fingerprint("club.mail.delivery.v1", str(challenge.pk)), 16)
    return f"{value % 1000000:06d}"


def send_code(challenge):
    action = {"login": "входа в клуб", "reset": "восстановления пароля"}.get(challenge.purpose, "привязки личной почты")
    if not send_mail(
        f"Мои кореша — код для {action}",
        f"Ваш код для {action}: {delivery_code(challenge)}\nОн действует 10 минут с момента запроса. Введите его в том же браузере.",
        settings.DEFAULT_FROM_EMAIL, [challenge.address],
    ):
        raise OSError("Mail delivery failed")


def issue(address, purpose, source, member=None):
    now = timezone.now()
    source = fingerprint("club.mail.source", source)
    with transaction.atomic():
        # Rate limits span multiple rows and also apply before the first row exists.
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(1280198985, 1)")
        EmailCode.objects.filter(created__lt=now - timedelta(days=1)).delete()
        recent = EmailCode.objects.filter(created__gte=now - timedelta(hours=1))
        by_address = recent.filter(address=address)
        if (by_address.filter(purpose=purpose, created__gt=now - COOLDOWN).exists() or by_address.count() >= 8
                or recent.filter(source=source).count() >= 60):
            raise CodeError("Слишком много запросов. Подождите минуту. Если лимит исчерпан, попробуйте через час.")
        identity = VerifiedEmail.objects.select_related("member__user").filter(address=address).first()
        if purpose == "login":
            member = identity.member if identity else None
            deliver = (member.is_active and member.user.is_active) if member else institution_email(address)
        elif purpose == "reset":
            member = identity.member if identity and identity.kind == "personal" else None
            deliver = member and member.is_active and member.user.is_active
        else:
            deliver = not institution_email(address) and (identity is None or identity.member_id == member.pk)
            EmailCode.objects.filter(member=member, purpose=purpose).update(digest="")
        EmailCode.objects.filter(address=address, purpose=purpose).update(digest="")
        challenge = EmailCode(address=address, purpose=purpose, member=member, source=source)
        challenge.digest = code_digest(challenge, delivery_code(challenge)) if deliver else ""
        challenge.save()
        if deliver and settings.QUEUE_EMAIL:
            MailDelivery.objects.create(challenge=challenge, available_at=now)
    if deliver and not settings.QUEUE_EMAIL:
        try:
            send_code(challenge)
        except OSError as exc:
            # Keep the same next step as an ineligible address when SMTP is unavailable.
            logger.warning("Synchronous code delivery failed (%s)", type(exc).__name__)
            EmailCode.objects.filter(pk=challenge.pk).update(digest="")
    return str(challenge.pk)


def deliver_next():
    now = timezone.now()
    # IMMEDIATE transactions serialize claims in SQLite. Release the database
    # before SMTP I/O. A crashed worker's claim expires automatically.
    with transaction.atomic():
        job = (MailDelivery.objects.select_for_update(skip_locked=True, of=("self",)).select_related("challenge")
               .filter(available_at__lte=now).order_by("available_at", "pk").first())
        if not job:
            return False
        challenge = job.challenge
        if not challenge.digest or challenge.attempts >= 5 or challenge.created + LIFETIME <= now:
            job.delete()
            return True
        if job.tries >= 4:
            EmailCode.objects.filter(pk=challenge.pk).update(digest="")
            job.delete()
            logger.error("Code delivery exhausted its retries")
            return True
        job.tries += 1
        job.available_at = now + timedelta(seconds=max(90, 5 * settings.EMAIL_TIMEOUT))
        job.save(update_fields=["tries", "available_at"])
    claim = MailDelivery.objects.filter(pk=challenge.pk, tries=job.tries)
    try:
        send_code(challenge)
    except OSError as exc:
        permanent = isinstance(exc, smtplib.SMTPResponseException) and 500 <= exc.smtp_code < 600
        if isinstance(exc, smtplib.SMTPRecipientsRefused):
            permanent = bool(exc.recipients) and all(500 <= status < 600 for status, _ in exc.recipients.values())
        retry_at = timezone.now() + timedelta(seconds=10 * 2 ** (job.tries - 1))
        if not permanent and job.tries < 4 and retry_at < challenge.created + LIFETIME:
            claim.update(available_at=retry_at)
            logger.warning("Retrying code delivery after attempt %d (%s)", job.tries, type(exc).__name__)
            return True
        with transaction.atomic():
            if claim.delete()[0]:
                EmailCode.objects.filter(pk=challenge.pk).update(digest="")
        logger.error("Code delivery failed after attempt %d (%s)", job.tries, type(exc).__name__)
    else:
        claim.delete()
    return True


def consume(challenge_id, purpose, code, member=None):
    """Commit attempt counts even when a code is rejected."""
    with transaction.atomic():
        challenge = EmailCode.objects.select_for_update().filter(pk=challenge_id, purpose=purpose).first()
        if (not challenge or not challenge.digest or challenge.created <= timezone.now() - LIFETIME
                or challenge.attempts >= 5 or (purpose in {"backup", "register"} and challenge.member_id != member.pk)):
            return None
        if not constant_time_compare(challenge.digest, code_digest(challenge, code)):
            challenge.attempts += 1
            challenge.save(update_fields=["attempts"])
            return None
        challenge.digest = ""
        challenge.save(update_fields=["digest"])
        identity = VerifiedEmail.objects.select_for_update().filter(address=challenge.address).first()
        if purpose == "login" and challenge.member_id is None:
            if identity or not institution_email(challenge.address):
                return None
            user = get_user_model().objects.create_user(username=uuid.uuid4().hex, email=challenge.address)
            member = Membership.objects.create(user=user, is_active=True, registration_step=Membership.Step.METHOD)
            VerifiedEmail.objects.create(member=member, kind="mai", address=challenge.address)
            return user
        active = Membership.objects.select_related("user").filter(
            pk=challenge.member_id, is_active=True, user__is_active=True,
        ).first()
        if not active:
            return None
        if purpose == "reset":
            return active.user if identity and identity.kind == "personal" and identity.member_id == active.pk else None
        if purpose == "login":
            return active.user if identity and identity.member_id == active.pk else None
        if identity and identity.member_id != active.pk:
            return None
        try:
            with transaction.atomic():
                VerifiedEmail.objects.update_or_create(member=active, kind="personal", defaults={"address": challenge.address})
        except IntegrityError:
            # A different membership confirmed this address concurrently.
            return None
        return active.user
