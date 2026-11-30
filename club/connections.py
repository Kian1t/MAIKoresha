import base64
import hashlib
import secrets
import time
from http.client import HTTPException
from urllib.parse import urlencode

import jwt
from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_GET, require_POST

from . import providers
from .avatars import warm_avatar_thumbnail
from .models import LinkedAccount, Membership
from .views import member_only


def back_to_provider(provider):
    return redirect(reverse("edit_profile", query={"section": "settings"}, fragment="service-" + provider))


@member_only
@require_POST
def connect(request, member, provider):
    label = LinkedAccount.Provider(provider).label
    if not providers.configured(provider):
        messages.error(request, f"Администратору нужно настроить подключение {label}.")
        return back_to_provider(provider)
    prefix = provider.upper()
    callback_url = getattr(settings, prefix + "_CALLBACK_URL") or request.build_absolute_uri(reverse(provider + "_callback"))
    verifier = secrets.token_urlsafe(48)
    flow = {
        "state": secrets.token_urlsafe(32), "verifier": verifier, "member": member.pk,
        "callback": callback_url, "started": time.time(),
    }
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "client_id": getattr(settings, prefix + "_CLIENT_ID"), "redirect_uri": callback_url, "response_type": "code",
        "state": flow["state"], "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if provider == "telegram":
        flow["nonce"] = secrets.token_urlsafe(32)
        params.update(scope="openid profile", nonce=flow["nonce"])
    elif provider == "hh":
        flow["share_direct"] = request.POST.get("share_direct") == "on"
        params.update(role="applicant", force_role="true", skip_choose_account="true")
    else:
        params["scope"] = ""
    request.session[provider + "_link"] = flow
    return redirect(providers.AUTHORIZE_URLS[provider] + "?" + urlencode(params))


@member_only
@require_GET
def callback(request, member, provider):
    label = LinkedAccount.Provider(provider).label
    flow = request.session.pop(provider + "_link", {})
    if (flow.get("member") != member.pk or not 0 <= time.time() - flow.get("started", 0) <= 600
            or not constant_time_compare(flow["state"], request.GET.get("state", ""))):
        messages.error(request, "Запрос на привязку истёк. Начните снова из редактора профиля.")
        return back_to_provider(provider)
    code = request.GET.get("code")
    if request.GET.get("error") or not code:
        messages.info(request, f"Привязка {label} отменена.")
        return back_to_provider(provider)
    exchange = {"code": code, "grant_type": "authorization_code", "redirect_uri": flow["callback"],
                "client_id": getattr(settings, provider.upper() + "_CLIENT_ID"), "code_verifier": flow["verifier"]}
    fetch = {"github": providers.github_identity, "hh": providers.hh_identity, "telegram": providers.telegram_identity}
    try:
        data = fetch[provider](exchange, flow)
        with transaction.atomic():
            LinkedAccount.objects.update_or_create(member=member, provider=provider, defaults=data)
            Membership.objects.filter(pk=member.pk, avatar_source__in=("auto", provider)).update(
                avatar_revision=F("avatar_revision") + 1)
    except IntegrityError:
        messages.error(request, f"Этот аккаунт {label} уже привязан к другому участнику.")
    except (OSError, HTTPException, ValueError, KeyError, TypeError, jwt.PyJWTError):
        messages.error(request, f"{label} не подтвердил привязку. Попробуйте ещё раз.")
    else:
        warm_avatar_thumbnail(member.pk)
        messages.success(request, f"Аккаунт {label} подключён. Данные обновлены.")
    return back_to_provider(provider)


@member_only
@require_POST
def disconnect(request, member, provider):
    with transaction.atomic():
        deleted, _ = member.linked_accounts.filter(provider=provider).delete()
        if deleted:
            Membership.objects.filter(pk=member.pk, avatar_source=provider).update(avatar_source="initials")
        if deleted and provider == "telegram":
            member.show_telegram = False
            member.save(update_fields=["show_telegram"])
    request.session.pop(provider + "_link", None)
    messages.success(request, f"Привязка {LinkedAccount.Provider(provider).label} удалена.")
    return back_to_provider(provider)


@member_only
@require_POST
def visibility(request, member, provider):
    value = request.POST.get("visible")
    if value not in {"0", "1"}:
        return HttpResponseBadRequest("Укажите видимость ссылки.")
    # Only the three registered provider routes reach this view.
    field = "show_" + provider
    setattr(member, field, value == "1")
    member.save(update_fields=[field])
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"visible": getattr(member, field)})
    label = LinkedAccount.Provider(provider).label
    messages.success(request, f"Показ ссылки {label} в профиле " + ("включён." if value == "1" else "выключен."))
    return back_to_provider(provider)
