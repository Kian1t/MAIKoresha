"""Time authenticated Django requests, with rolled-back writes and local image/mail providers."""
import argparse
import json
import os
import statistics
import sys
import time
from contextlib import contextmanager, ExitStack
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test import Client, override_settings
from django.urls import reverse

from club import avatars, email_codes, forms, thumbnails
from club.models import LinkedAccount, Membership, Profile, Project, Skill
from fixture import image_bytes
from projects import covers


@contextmanager
def rollback():
    with transaction.atomic():
        yield
        transaction.set_rollback(True)


def sample(case, data, delay):
    member = Membership.objects.select_related("user").get(user__username="demo-misha")
    client = Client()
    client.force_login(member.user)
    profile = Profile.objects.get(member=member)
    person_form = dict(name=profile.name, study_group=profile.study_group, map_photo="on",
                       skills=[Skill.objects.get(slug="python").pk])
    project = Project.objects.create(owner=profile, title="Проверка", description="Описание")
    project_form = dict(title=project.title, description=project.description, contribution="Работа")
    edit = reverse("projects:edit", args=[project.pk])
    repo = "https://github.com/example/perf"
    fields = dict(ms=0, sql_ms=0, queries=0, image_ms=0, provider_ms=0, provider_calls=0)

    def sql(execute, statement, params, many, context):
        begin = time.perf_counter()
        try:
            return execute(statement, params, many, context)
        finally:
            fields["queries"] += 1
            fields["sql_ms"] += (time.perf_counter() - begin) * 1000

    def track(key, function):
        def timed(*args, **kwargs):
            begin = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                fields[key] += (time.perf_counter() - begin) * 1000
        return timed

    def provider(url, *args, **kwargs):
        fields["provider_calls"] += 1
        time.sleep(delay / 1000)
        if url == repo:
            return b'<meta property="og:image" content="https://repository-images.githubusercontent.com/1/cover">'
        return data

    def upload():
        return SimpleUploadedFile("photo.jpg", data, "image/jpeg")

    auth_client = Client()
    login = dict(email=f"perf-login@{settings.MAI_EMAIL_DOMAIN}")
    expected = 302
    with ExitStack() as stack:
        for module, name in [(avatars, "prepare_photo"), (avatars, "webp"), (forms, "webp"), (covers, "webp")]:
            stack.enter_context(patch.object(module, name, track("image_ms", getattr(module, name))))
        for module in (avatars, covers):
            stack.enter_context(patch.object(module, "download", track("provider_ms", provider)))
        if case == "code-request":
            action = lambda: auth_client.post("/login/", login)
        elif case == "mail-delivery":
            auth_client.post("/login/", login)
            def action():
                assert email_codes.deliver_next()
        elif case == "verify-first-login":
            auth_client.post("/login/", login)
            code = email_codes.delivery_code(email_codes.EmailCode.objects.get(address=login["email"]))
            action = lambda: auth_client.post("/login/code/", {"code": code})
        elif case == "profile-save":
            action = lambda: client.post("/me/", person_form)
        elif case == "avatar-upload":
            action = lambda: client.post("/me/avatar/", {"photo": upload()})
        elif case.startswith("avatar-"):
            LinkedAccount.objects.create(member=member, provider="github", external_id="perf-provider",
                                         details={"photo": "https://avatars.githubusercontent.com/u/123"})
            member.avatar_source = "github"
            member.save(update_fields=["avatar_source"])
            if case == "avatar-source":
                action = lambda: client.post("/me/avatar/", {"avatar_source": "github"})
            else:
                url = member.thumbnail_url
                headers = {}
                if case != "avatar-cold":
                    built = client.get(url)
                    assert built.status_code == 200
                    if case == "avatar-revalidate":
                        headers["HTTP_IF_NONE_MATCH"] = built["ETag"]
                expected = 304 if headers else 200
                action = lambda: client.get(url, **headers)
        elif case == "cover-upload":
            action = lambda: client.post(edit, {**project_form, "cover_file": upload()})
        elif case in {"cover-import", "cover-refresh", "cover-hit"}:
            if case == "cover-refresh":
                project.repository_url = repo
                project.save(update_fields=["repository_url"])
                action = lambda: client.post(reverse("projects:refresh_cover", args=[project.pk]))
            else:
                if case == "cover-hit":
                    covers.repository_thumbnail(repo)
                action = lambda: client.post(edit, {**project_form, "repository_url": repo})
        elif case in {"cover-image-cold", "cover-image-warm"}:
            response = client.post(edit, {**project_form, "repository_url": repo})
            assert response.status_code == 302
            project.refresh_from_db()
            url = reverse("projects:cover", args=[project.pk, covers.cover_version(repo)])
            if case == "cover-image-warm":
                assert client.get(url).status_code == 200
            action = lambda: client.get(url)
            expected = 200
        elif case.startswith("cover-read"):
            image = thumbnails.webp(BytesIO(data), (640, 320))
            from projects.models import ProjectCover
            ProjectCover.objects.create(project=project, digest=thumbnails.digest(image), image=image)
            url = reverse("projects:cover", args=[project.pk, thumbnails.digest(image)])
            headers = {}
            if case.endswith("304"):
                r = client.get(url)
                assert r.status_code == 200
                headers["HTTP_IF_NONE_MATCH"] = r["ETag"]
            expected = 304 if headers else 200
            action = lambda: client.get(url, **headers)
        else:
            action = lambda: client.post(edit, project_form)
        for key in fields:
            fields[key] = 0
        with connection.execute_wrapper(sql):
            begin = time.perf_counter()
            response = action()
            fields["ms"] = (time.perf_counter() - begin) * 1000
        if response is not None:
            assert response.status_code == expected, (case, response.status_code)
            fields["bytes"] = len(response.content)
    return fields


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=9)
    parser.add_argument("--provider-ms", type=int, default=80)
    args = parser.parse_args()
    if args.repeats < 1 or args.provider_ms < 0:
        parser.error("Choose at least one sample and a nonnegative provider delay.")
    db = settings.DATABASES["default"]
    if settings.PRODUCTION or db["HOST"] not in {"127.0.0.1", "localhost", "::1"} or not db["NAME"].startswith("perf_"):
        raise SystemExit("Use a local perf_* database.")
    data = image_bytes()
    cases = ("code-request", "mail-delivery", "verify-first-login", "profile-save", "avatar-upload", "avatar-source",
             "avatar-cold", "avatar-warm", "avatar-revalidate", "project-save", "cover-upload", "cover-import",
             "cover-refresh", "cover-hit", "cover-image-cold", "cover-image-warm", "cover-read-200", "cover-read-304")
    output = {}
    with override_settings(QUEUE_EMAIL=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        for case in cases:
            values = []
            for i in range(args.repeats + 1):
                with rollback():
                    row = sample(case, data, args.provider_ms)
                    if i:
                        values.append(row)
            output[case] = {key: round(statistics.median(v[key] for v in values), 2) for key in values[0]}
            if len(values) >= 4:
                q1, _, q3 = statistics.quantiles((v["ms"] for v in values), method="inclusive")
                output[case]["request_q1_q3_ms"] = [round(q1, 2), round(q3, 2)]
    print(json.dumps(output, indent=2))
