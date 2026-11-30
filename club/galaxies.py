"""Lightweight topology and keyset pages for the club map."""
from collections import defaultdict
from math import ceil, sqrt

from django.db.models import CharField, Count, Exists, Func, OuterRef, Prefetch, Q
from django.db.models.fields.json import KT
from django.urls import reverse

from projects.models import TeamOpening
from projects.recruitment import published_projects
from .groups import cohort, legacy_map_label, parse_group
from .models import LinkedAccount, Profile

BATCH = 18


def map_profiles():
    return Profile.objects.filter(member__is_active=True, member__user__is_active=True).alias(
        cohort_id=Func("study_group", "study_year", "is_graduate", "graduation_year",
                       function="club_map_cohort", output_field=CharField())
    ).select_related("member").prefetch_related("skills", Prefetch("member__linked_accounts",
        queryset=LinkedAccount.objects.only("member_id", "provider", "url").annotate(photo_value=KT("details__photo"))))


def region(profile):
    return cohort(profile.study_group, profile.study_year, profile.is_graduate, profile.graduation_year)


def cohort_profiles(key):
    galaxy, separator, label = key.partition(":")
    profiles = map_profiles()
    if not separator:
        return profiles.none()
    if galaxy == "alumni":
        if label and not (label.isascii() and label.isdecimal() and len(label) == 4):
            return profiles.none()
        return profiles.filter(is_graduate=True, graduation_year=int(label) if label else None)
    profiles = profiles.filter(is_graduate=False)
    if label:
        profiles = profiles.filter(study_group=label)
    return profiles.filter(cohort_id=key)


def star(profile, member):
    return {"id": profile.pk, "name": profile.name, "group": profile.study_group, "region": region(profile),
            "self": profile.member_id == member.pk, "url": reverse("person", args=[profile.pk]),
            "skills": [skill.name for skill in profile.skills.all()],
            "avatar": profile.member.thumbnail_url if profile.map_photo else "",
            "available": profile.opportunity == "project"}


def page(query, member, after=0):
    rows = list(query.filter(pk__gt=after).order_by("pk")[:BATCH + 1])
    return {"people": [star(profile, member) for profile in rows[:BATCH]],
            "after": rows[BATCH - 1].pk if len(rows) > BATCH else None}


def topology():
    counts = defaultdict(int)
    for group, course, graduate, year, n in map_profiles().order_by().values_list(
            "study_group", "study_year", "is_graduate", "graduation_year").annotate(total=Count("pk")):
        counts[cohort(group, course, graduate, year)] += n
    galaxies = {key: [] for key in ("1", "2", "alumni")}
    for key, count in sorted(counts.items()):
        galaxy, raw = key.split(":", 1)
        if galaxy == "alumni":
            label = raw or "Год выпуска не указан"
        else:
            info = parse_group(raw)
            label = info.map_label if info else legacy_map_label(raw) or raw or "Группа не указана"
        galaxies.setdefault(galaxy, []).append(dict(id=key, label=label, full=raw or label, count=count,
                                                    r=ceil(54 + 36 * sqrt(count))))
    order = sorted(galaxies, key=lambda g: int(g) if g.isdigit() else 8 if g == "unknown" else 9)
    boxes = []
    for key in order:
        clusters = galaxies[key]
        columns = max(1, ceil(sqrt(len(clusters))))
        cell = 2 * max((c["r"] for c in clusters), default=70) + 32
        width = columns * cell + 100
        height = max(1, ceil(len(clusters) / columns)) * cell + 118
        label = "Выпускники" if key == "alumni" else "Курс не указан" if key == "unknown" else f"{key} курс"
        boxes.append(dict(id=key, label=label, w=width, h=height, clusters=clusters))
        for i, cluster in enumerate(clusters):
            cluster.update(x=50 + (i % columns + .5) * cell, y=80 + (i // columns + .5) * cell)
    # Pack fixed-size territories before the first star is sent.
    columns = ceil(sqrt(len(boxes)))
    y = 0
    for start in range(0, len(boxes), columns):
        row = boxes[start:start + columns]
        x = 0
        for box in row:
            box.update(x=x, y=y)
            for cluster in box["clusters"]:
                cluster["x"] += x
                cluster["y"] += y
            x += box["w"] + 95
        y += max(box["h"] for box in row) + 95
    return boxes


def first_sky(member):
    own = map_profiles().filter(member=member).first()
    area = region(own) if own else ""
    first = {"people": [], "after": None}
    nearest = area if own and area.partition(":")[2] else None
    if nearest:
        first = page(cohort_profiles(nearest), member)
    if own and all(p["id"] != own.pk for p in first["people"]):
        first["people"].insert(0, star(own, member))
    return {**first, "nearest": nearest, "galaxies": topology()}


def team(projects):
    return map_profiles().filter(Q(owned_projects__in=projects) | Q(contributions__project__in=projects)).distinct()


def works(profile):
    return published_projects().filter(Q(owner=profile) | Q(contributions__profile=profile)).distinct()


def relationships(viewer, selected):
    if not viewer or viewer.pk == selected.pk:
        return {}
    mine, theirs = works(viewer), works(selected)
    common = list(theirs.filter(pk__in=mine.values("pk")).order_by("title").values("id", "title")[:8])
    mutual = team(mine).filter(pk__in=team(theirs).values("pk")).exclude(pk__in=[viewer.pk, selected.pk])
    return {"shared": common, "coauthors": list(mutual.order_by("name").values("id", "name")[:8])}


def project_index():
    return published_projects().annotate(recruiting=Exists(
        TeamOpening.objects.filter(project=OuterRef("pk"), closed=False)
    )).order_by("title", "pk").values("id", "title", "owner_id", "recruiting")
