"""Extend the repository demo in a fresh local benchmark database."""
import argparse
import json
import os
import random
import sys
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from PIL import Image

from club.models import Contribution, Membership, Profile, Project, Skill, UploadedAvatar
from club.thumbnails import digest, webp
from projects.models import ProjectCover, TeamOpening


def image_bytes():
    # Fixed noise and dimensions keep the encoding work and transferred bytes comparable.
    image = Image.frombytes("RGB", (240, 160), random.Random(37).randbytes(240 * 160 * 3))
    image = image.resize((960, 640), Image.Resampling.BICUBIC)
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=86)
    return buffer.getvalue()


@transaction.atomic
def populate(extra):
    database = settings.DATABASES["default"]
    if (settings.PRODUCTION or not settings.DEMO_MODE or database["ENGINE"] != "django.db.backends.postgresql"
            or database["HOST"] not in {"127.0.0.1", "::1", "localhost"}
            or not database["NAME"].startswith("perf_")):
        raise ValueError("Use a dedicated local perf_* PostgreSQL demo database.")
    if not Profile.objects.filter(member__user__username="demo-misha").exists():
        raise ValueError("Run migrate and seed_demo first.")
    if get_user_model().objects.filter(username__startswith="perf-fixture-").exists():
        raise ValueError("Fixture is already installed. Use a fresh database for another size.")
    skills = Skill.objects.in_bulk(field_name="slug")
    people = []
    for i in range(extra + 4):
        user = get_user_model().objects.create(username=f"perf-fixture-{i}", password="!")
        member = Membership.objects.create(user=user, is_active=True)
        course = (i // 18) % 4 + 1
        group = f"М8О-{course}{i // 72 % 10 + 1:02}БВ-{27 - course}"
        graduate = i < 4 or i % 23 == 0
        person = Profile.objects.create(member=member, name=f"Участник Стендов {i:04}",
                                        study_group=group, is_graduate=graduate,
                                        graduation_year=2023 + i % 3 if graduate else None,
                                        opportunity="project")
        person.skills.set([skills["python"], skills[("sql", "git", "react")[i % 3]]])
        people.append(person)
        if i % 6 == 5:
            project = Project.objects.create(owner=people[i - 5], title=f"Стенд {i // 6:03}",
                                             description="Проект синтетической команды")
            Contribution.objects.bulk_create([Contribution(profile=p, project=project, text="Разработка")
                                              for p in people[max(0, i - 6):i + 1]])
            project.technologies.add(skills["python"])
            if i % 30 == 5:
                TeamOpening.objects.create(project=project, role="Разработчик")
    data = image_bytes()
    cover = webp(BytesIO(data), (640, 320))
    avatars = list(Profile.objects.select_related("member").order_by("pk"))[::6]
    for person in avatars:
        UploadedAvatar.objects.create(member=person.member, image=data)
        Membership.objects.filter(pk=person.member_id).update(avatar_source="upload", avatar_revision=1)
        Profile.objects.filter(pk=person.pk).update(map_photo=True)
    for project in list(Project.objects.order_by("pk"))[::3]:
        ProjectCover.objects.create(project=project, image=cover, digest=digest(cover))
    return dict(profiles=Profile.objects.count(), graduates=Profile.objects.filter(is_graduate=True).count(),
                groups=Profile.objects.values("study_group").order_by().distinct().count(),
                projects=Project.objects.count(), contributions=Contribution.objects.count(),
                avatars=UploadedAvatar.objects.count(), covers=ProjectCover.objects.count())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extra", type=int, default=0)
    result = populate(parser.parse_args().extra)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
    print(json.dumps(result))
