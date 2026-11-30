import re

from django.db.models import Exists, OuterRef, Prefetch
from django.utils import timezone

from .groups import parse_group
from .models import Contribution, Profile, Project, Skill


EXPERIENCE = {
    "none": ("Опыт пока не указан", 0, 0),
    "junior": ("До года", 1, 11),
    "middle": ("От года до 3 лет", 12, 35),
    "senior": ("От 3 лет", 36, None),
}


def published_profiles():
    credits = Contribution.objects.filter(project__owner__member__is_active=True, project__owner__member__user__is_active=True)
    return Profile.objects.filter(member__is_active=True, member__user__is_active=True).annotate(
        in_project=Exists(Project.objects.filter(owner_id=OuterRef("pk"))) | Exists(credits.filter(profile_id=OuterRef("pk"))),
    ).prefetch_related(
        "skills", Prefetch("contributions", queryset=credits.select_related("project")),
    )


def year_of_study(profile):
    if profile.group_info:
        return profile.group_info.course
    if profile.study_year:
        return profile.study_year
    match = re.search(r"\b([1-6])(?:-й)?\s*курс\b|\bкурс\s*([1-6])\b", profile.study_group, re.I)
    return int(match.group(1) or match.group(2)) if match else None


def months_worked(jobs, today):
    """Count calendar months once, including both endpoints."""
    def month(date):
        return date.year * 12 + date.month

    total = 0
    last = 0
    for job in sorted(jobs, key=lambda item: item.start):
        end = month(job.end or today)
        total += max(0, end - max(month(job.start), last + 1) + 1)
        last = max(last, end)
    return total


def search_context(params, people=None):
    selected = set(filter(None, params.getlist("skill")))
    query = params.get("q", "").strip()[:150]
    query_group = parse_group(query)
    words = (query_group.code if query_group else query).casefold().split()
    level = params.get("experience", "")
    opportunity = params.get("opportunity", "")
    group = " ".join(params.get("group", "").split())
    selected_group = parse_group(group)
    if selected_group:
        group = selected_group.code
    institute = params.get("institute", "")
    program = params.get("program", "")
    admission = params.get("admission", "")
    institutes, programs, admissions = set(), {}, set()
    year = params.get("year", "")
    groups = {}
    _, minimum, maximum = EXPERIENCE.get(level, ("", 0, None))
    today = timezone.localdate()
    matches = []
    if people is None:
        people = published_profiles().prefetch_related("jobs")
    for person in people:
        info = person.group_info
        group_name = info.code if info else " ".join(person.study_group.split())
        if info:
            institutes.add(info.institute)
            programs[info.program] = info.education
            admissions.add(info.admission_year)
        if group_name:
            groups.setdefault(group_name.casefold(), group_name)
        if group and group.casefold() != group_name.casefold():
            continue
        if institute and (not info or institute != str(info.institute)):
            continue
        if program and (not info or program != info.program):
            continue
        if admission and (not info or admission != str(info.admission_year)):
            continue
        if year and str(year_of_study(person) or "") != year:
            continue
        if opportunity and opportunity != person.opportunity:
            continue
        skills = list(person.skills.all())
        if not selected.issubset(skill.slug for skill in skills):
            continue
        jobs = list(person.jobs.all())
        months = months_worked(jobs, today)
        if months < minimum or (maximum is not None and months > maximum):
            continue
        if words:
            terms = [person.name, person.study_group, person.desired_role, *(s.name for s in skills)]
            for job in jobs:
                terms.extend([job.role, job.organization, job.description])
            terms.extend(item.project.title for item in person.contributions.all())
            haystack = " ".join(terms).casefold()
            if not all(word in haystack for word in words):
                continue
        matches.append({"person": person, "months": months, "job": jobs[0] if jobs else None})
    return {
        "matches": matches, "selected": selected, "skills": Skill.objects.order_by("category", "name"),
        "opportunity": opportunity, "opportunities": Profile.OPPORTUNITIES,
        "query": query, "level": level, "levels": [(key, value[0]) for key, value in EXPERIENCE.items()],
        "group": groups.get(group.casefold(), group), "study_groups": sorted(groups.values(), key=str.casefold),
        "year": year, "study_years": [str(n) for n, _ in Profile._meta.get_field("study_year").choices],
        "institute": institute, "institutes": [str(n) for n in sorted(institutes)],
        "program": program, "programs": sorted(programs.items()),
        "admission": admission, "admissions": [str(n) for n in sorted(admissions, reverse=True)],
        "filtered": bool(selected or query or level or opportunity or group or year or institute or program or admission),
    }
