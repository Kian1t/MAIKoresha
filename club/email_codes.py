import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import EmailCode, Membership, PilotInvitation, VerifiedEmail


LIFETIME = timedelta(minutes=10)
COOLDOWN = timedelta(seconds=60)


class CodeError(Exception):
    pass


def institution_email(address):
    return address.rpartition("@")[2] == settings.MAI_EMAIL_DOMAIN


def admitted(address):
    return institution_email(address) and PilotInvitation.objects.filter(email=address).exists()


def fingerprint(key, value):
    return salted_hmac(key, value, algorithm="sha256").hexdigest()


def code_digest(challenge, code):
    return fingerprint("club.mail.code", f"{challenge.pk}:{code}")


def issue(address, purpose, source, member=None):
    now = timezone.now()
    source = fingerprint("club.mail.source", source)
    code = f"{secrets.randbelow(1000000):06d}"
    with transaction.atomic():
        EmailCode.objects.filter(created__lt=now - timedelta(days=1)).delete()
        recent = EmailCode.objects.filter(created__gte=now - timedelta(hours=1))
        by_address = recent.filter(address=address)
        if (by_address.filter(purpose=purpose, created__gt=now - COOLDOWN).exists() or by_address.count() >= 8
                or recent.filter(source=source).count() >= 60):
            raise CodeError("Слишком много запросов. Подождите минуту. Если лимит исчерпан, попробуйте через час.")
        identity = VerifiedEmail.objects.select_related("member__user").filter(address=address).first()
        if purpose == "login":
            member = identity.member if identity else None
            deliver = (member.is_active and member.user.is_active) if member else admitted(address)
        else:
            deliver = not institution_email(address) and (identity is None or identity.member_id == member.pk)
            EmailCode.objects.filter(member=member, purpose="backup").update(digest="")
        EmailCode.objects.filter(address=address, purpose=purpose).update(digest="")
        challenge = EmailCode(address=address, purpose=purpose, member=member, source=source)
        challenge.digest = code_digest(challenge, code) if deliver else ""
        challenge.save()
    if deliver:
        action = "входа в клуб" if purpose == "login" else "привязки личной почты"
        try:
            sent = send_mail(
                f"Мои кореша — код для {action}",
                f"Ваш код для {action}: {code}\nОн действует 10 минут. Введите его в том же браузере.",
                settings.DEFAULT_FROM_EMAIL, [address],
            )
            if not sent:
                raise OSError("Mail delivery failed")
        except OSError as exc:
            EmailCode.objects.filter(pk=challenge.pk).update(digest="")
            raise CodeError("Письмо не удалось отправить. Попробуйте ещё раз позже.") from exc
    return str(challenge.pk)


def consume(challenge_id, purpose, code, member=None):
    """Commit attempt counts even when a code is rejected."""
    with transaction.atomic():
        challenge = EmailCode.objects.select_for_update().filter(pk=challenge_id, purpose=purpose).first()
        if (not challenge or not challenge.digest or challenge.created <= timezone.now() - LIFETIME
                or challenge.attempts >= 5 or (purpose == "backup" and challenge.member_id != member.pk)):
            return None
        if not constant_time_compare(challenge.digest, code_digest(challenge, code)):
            challenge.attempts += 1
            challenge.save(update_fields=["attempts"])
            return None
        challenge.digest = ""
        challenge.save(update_fields=["digest"])
        identity = VerifiedEmail.objects.filter(address=challenge.address).first()
        if purpose == "login" and challenge.member_id is None:
            if identity or not admitted(challenge.address):
                return None
            user = get_user_model().objects.create_user(username=uuid.uuid4().hex, email=challenge.address)
            member = Membership.objects.create(user=user, is_active=True)
            VerifiedEmail.objects.create(member=member, kind="mai", address=challenge.address)
            PilotInvitation.objects.filter(email=challenge.address).delete()
            return user
        active = Membership.objects.select_related("user").filter(
            pk=challenge.member_id, is_active=True, user__is_active=True,
        ).first()
        if not active:
            return None
        if purpose == "login":
            return active.user if identity and identity.member_id == active.pk else None
        if identity and identity.member_id != active.pk:
            return None
        VerifiedEmail.objects.update_or_create(member=active, kind="personal", defaults={"address": challenge.address})
        return active.user
