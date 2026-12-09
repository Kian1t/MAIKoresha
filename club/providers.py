"""Read profile data after the member authorizes the provider. Tokens stay in memory."""
import base64
import json
import logging
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import jwt
from django.conf import settings
from django.utils.crypto import constant_time_compare


logger = logging.getLogger(__name__)

AUTHORIZE_URLS = {
    "github": "https://github.com/login/oauth/authorize",
    "telegram": "https://oauth.telegram.org/auth",
}
TELEGRAM_ISSUER = "https://oauth.telegram.org"
telegram_keys = jwt.PyJWKClient(TELEGRAM_ISSUER + "/.well-known/jwks.json", timeout=8)


def configured(provider):
    prefix = provider.upper()
    return bool(getattr(settings, prefix + "_CLIENT_ID") and getattr(settings, prefix + "_CLIENT_SECRET"))


def read_json(url, *, form=None, headers=None):
    data = urlencode(form).encode() if form is not None else None
    request = Request(url, data=data, headers={"Accept": "application/json", "User-Agent": "MAI-Koresha", **(headers or {})})
    with urlopen(request, timeout=10) as response:
        body = json.load(response)
    if not isinstance(body, dict):
        raise ValueError("Expected JSON object")
    return body


def text_value(value, limit=200):
    return value.strip()[:limit] if isinstance(value, str) else ""


def photo_url(value):
    url = text_value(value, 2048)
    try:
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username:
            return url
    except ValueError:
        pass
    return ""


def identity(external_id, *, username="", url="", **details):
    if type(external_id) not in (str, int) or not 0 < len(str(external_id).strip()) <= 128:
        raise ValueError("Invalid provider ID")
    return {"external_id": str(external_id), "username": username, "url": url,
            "details": {key: value for key, value in details.items() if value != "" and value is not None}}


def github_identity(exchange, flow):
    token = read_json("https://github.com/login/oauth/access_token", form={
        **exchange, "client_secret": settings.GITHUB_CLIENT_SECRET,
    })["access_token"]
    info = read_json("https://api.github.com/user", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
    })
    login = info["login"]
    if type(info["id"]) is not int or info["id"] <= 0 or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}", login):
        raise ValueError("Invalid GitHub identity")
    return identity(info["id"], username=login, url=f"https://github.com/{login}",
                    name=text_value(info.get("name"), 100), bio=text_value(info.get("bio"), 500),
                    city=text_value(info.get("location")), company=text_value(info.get("company")),
                    repos=info.get("public_repos"), photo=photo_url(info.get("avatar_url")))


def telegram_identity(exchange, flow):
    credentials = f"{settings.TELEGRAM_CLIENT_ID}:{settings.TELEGRAM_CLIENT_SECRET}".encode()
    stage = "token_exchange"
    try:
        tokens = read_json(TELEGRAM_ISSUER + "/token", form=exchange, headers={
            "Authorization": "Basic " + base64.b64encode(credentials).decode(),
        })
        token = tokens["id_token"]
        stage = "signing_key_lookup"
        key = telegram_keys.get_signing_key_from_jwt(token)
        stage = "id_token_validation"
        info = jwt.decode(token, key.key, algorithms=["RS256"], issuer=TELEGRAM_ISSUER,
                          audience=settings.TELEGRAM_CLIENT_ID,
                          options={"require": ["sub", "iat", "exp", "aud", "iss"], "strict_aud": True})
    except UnicodeDecodeError as error:
        # Record the decoding stage and compression marker without logging the payload.
        logger.warning("Telegram OAuth decode failed stage=%s offset=%d gzip=%s",
                       stage, error.start, error.object.startswith(b"\x1f\x8b"))
        raise
    # Requests started before the switch to Telegram's documented code flow sent a nonce.
    if "nonce" in flow and not constant_time_compare(info.get("nonce", ""), flow["nonce"]):
        raise ValueError("Invalid Telegram nonce")
    username = text_value(info.get("preferred_username"))
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username):
        username = ""
    first, last = text_value(info.get("given_name")), text_value(info.get("family_name"))
    return identity(info["sub"], username=username, url=f"https://t.me/{username}" if username else "",
                    name=text_value(info.get("name"), 100) or " ".join(filter(None, (first, last)))[:100],
                    first_name=first, last_name=last, photo=photo_url(info.get("picture")))
