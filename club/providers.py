"""Read profile data after the member authorizes the provider. Tokens stay in memory."""
import base64
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import jwt
from django.conf import settings
from django.utils.crypto import constant_time_compare


AUTHORIZE_URLS = {
    "github": "https://github.com/login/oauth/authorize",
    "hh": "https://hh.ru/oauth/authorize",
    "telegram": "https://oauth.telegram.org/auth",
}
TELEGRAM_ISSUER = "https://oauth.telegram.org"
telegram_keys = jwt.PyJWKClient(TELEGRAM_ISSUER + "/.well-known/jwks.json", timeout=8)


def configured(provider):
    prefix = provider.upper()
    return bool(getattr(settings, prefix + "_CLIENT_ID") and getattr(settings, prefix + "_CLIENT_SECRET")
                and (provider != "hh" or settings.HH_CONTACT_EMAIL))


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


def hh_identity(exchange, flow):
    agent = f"MAI-Koresha/1.0 ({settings.HH_CONTACT_EMAIL})"
    headers = {"HH-User-Agent": agent, "User-Agent": agent}
    token = read_json("https://api.hh.ru/token", form={
        **exchange, "client_secret": settings.HH_CLIENT_SECRET,
    }, headers=headers)["access_token"]
    headers["Authorization"] = f"Bearer {token}"
    info = read_json("https://api.hh.ru/me", headers=headers)
    if not info.get("is_applicant"):
        raise ValueError("Applicant account required")
    first, last = text_value(info.get("first_name")), text_value(info.get("last_name"))
    result = identity(info["id"], first_name=first, last_name=last, name=" ".join(filter(None, (first, last)))[:100])
    try:
        resumes = read_json("https://api.hh.ru/resumes/mine", headers=headers)["items"]
    except HTTPError as error:
        if error.code == 403:
            return result
        raise
    available = [r for r in resumes if not r.get("blocked") and re.fullmatch(r"[a-zA-Z0-9]{1,100}", r.get("id") or "")]
    if not available:
        return result
    allowed = {"everyone", "direct"} if flow.get("share_direct") else {"everyone"}

    def shareable(resume):
        return (not resume.get("blocked") and (resume.get("status") or {}).get("id") == "published"
                and ((resume.get("access") or {}).get("type") or {}).get("id") in allowed)

    resume = max(available, key=lambda r: (shareable(r), r.get("updated_at") or "", r["id"]))
    resume_id = resume["id"]
    try:
        full = read_json(f"https://api.hh.ru/resumes/{resume_id}", headers=headers)
    except HTTPError as error:
        if error.code not in (403, 404):
            raise
        return result
    resume = {**resume, **full}
    if shareable(resume):
        result["url"] = f"https://hh.ru/resume/{resume_id}"
    first = first or text_value(resume.get("first_name"))
    last = last or text_value(resume.get("last_name"))
    result["details"].update({
        "name": " ".join(filter(None, (first, last)))[:100], "first_name": first, "last_name": last,
        "role": text_value(resume.get("title"), 120), "city": text_value((resume.get("area") or {}).get("name")),
        "months": (resume.get("total_experience") or {}).get("months"), "bio": text_value(resume.get("skills"), 2000),
        "skills": [text_value(s, 80) for s in (resume.get("skill_set") or []) if isinstance(s, str)][:100],
        "photo": photo_url((resume.get("photo") or {}).get("medium")),
        "experience": [{"company": text_value(job.get("company")), "role": text_value(job.get("position")),
                        "start": text_value(job.get("start")), "end": text_value(job.get("end"))}
                       for job in (resume.get("experience") or []) if isinstance(job, dict)],
        "education": [text_value(item.get("name")) for item in (resume.get("education") or {}).get("primary", [])
                      if isinstance(item, dict) and item.get("name")],
        "shared_direct": bool(result["url"] and ((resume.get("access") or {}).get("type") or {}).get("id") == "direct"),
    })
    return result


def telegram_identity(exchange, flow):
    credentials = f"{settings.TELEGRAM_CLIENT_ID}:{settings.TELEGRAM_CLIENT_SECRET}".encode()
    tokens = read_json(TELEGRAM_ISSUER + "/token", form=exchange, headers={
        "Authorization": "Basic " + base64.b64encode(credentials).decode(),
    })
    token = tokens["id_token"]
    key = telegram_keys.get_signing_key_from_jwt(token)
    info = jwt.decode(token, key.key, algorithms=["RS256"], issuer=TELEGRAM_ISSUER,
                      audience=settings.TELEGRAM_CLIENT_ID,
                      options={"require": ["sub", "iat", "exp", "aud", "iss"], "strict_aud": True})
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
