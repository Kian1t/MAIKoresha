from django.core.paginator import Paginator
from django.db.models import Aggregate, Count, Exists, Func, IntegerField, OuterRef, Prefetch, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.db.models.fields.json import KT
from django.utils import timezone

from .experience import month_index, total_months
from .groups import parse_group
from .models import Contribution, LinkedAccount, Profile, Project, Skill, WorkExperience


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
    ).select_related("member").prefetch_related(
        Prefetch("member__linked_accounts", queryset=LinkedAccount.objects.only("member_id", "provider", "url").annotate(
            photo_value=KT("details__photo"),
        )),
        "skills", Prefetch("contributions", queryset=credits.select_related("project")),
    )


PAGE_SIZE = 36


def filter_words(people, words):
    for word in dict.fromkeys(words):
        jobs = WorkExperience.objects.filter(profile_id=OuterRef("pk")).filter(
            Q(role__casefold__contains=word) | Q(organization__casefold__contains=word) | Q(description__casefold__contains=word)
        )
        skills = Skill.objects.filter(profile=OuterRef("pk"), name__casefold__contains=word)
        credits = Contribution.objects.filter(profile_id=OuterRef("pk"), project__title__casefold__contains=word,
            project__owner__member__is_active=True, project__owner__member__user__is_active=True)
        people = people.filter(Q(name__casefold__contains=word) | Q(study_group__casefold__contains=word) | Q(desired_role__casefold__contains=word)
                               | Exists(jobs) | Exists(skills) | Exists(credits))
    return people


def filter_experience(people, level, today):
    _, minimum, maximum = EXPERIENCE[level]
    jobs = WorkExperience.objects.filter(profile_id=OuterRef("pk")).order_by().values("profile_id").annotate(
        months=Aggregate("start", Coalesce("end", Value(today)), function="club_work_months", output_field=IntegerField()),
    )
    people = people.alias(months=Coalesce(Subquery(jobs.values("months")), 0)).filter(months__gte=minimum)
    return people if maximum is None else people.filter(months__lte=maximum)


def search_context(params, *, include_matches=True):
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
    people = published_profiles()
    eligible_groups = []
    for raw in people.order_by().values_list("study_group", flat=True).distinct():
        info = parse_group(raw)
        name = info.code if info else " ".join(raw.split())
        if info:
            institutes.add(info.institute)
            programs[info.program] = info.education
            admissions.add(info.admission_year)
        if name:
            groups.setdefault(name.casefold(), name)
        if ((not group or group.casefold() == name.casefold())
                and (not institute or info and institute == str(info.institute))
                and (not admission or info and admission == str(info.admission_year))
                and (not program or info and program == info.program)):
            eligible_groups.append(raw)
    if group or institute or program or admission:
        people = people.filter(study_group__in=eligible_groups)
    if year:
        if year not in {"1", "2", "3", "4", "5", "6"}:
            people = people.none()
        else:
            people = people.alias(course=Func("study_group", "study_year", function="club_study_course",
                                               output_field=IntegerField())).filter(course=int(year), is_graduate=False)
    if opportunity:
        people = people.filter(opportunity=opportunity)
    if selected:
        membership = Profile.skills.through.objects.filter(profile_id=OuterRef("pk"), skill__slug__in=selected)
        people = people.filter(Exists(membership.values("profile_id").annotate(n=Count("pk")).filter(n=len(selected))))
    today = timezone.localdate()
    if level in EXPERIENCE:
        people = filter_experience(people, level, today)
    people = filter_words(people, words)
    page = Paginator(people.prefetch_related("jobs"), PAGE_SIZE).get_page(params.get("batch")) if include_matches else None
    matches = []
    for person in page or ():
        jobs = list(person.jobs.all())
        months = total_months((month_index(job.start), month_index(job.end or today)) for job in jobs)
        matches.append({"person": person, "months": months, "job": jobs[0] if jobs else None})
    return {
        "matches": matches, "page": page, "selected": selected, "skills": Skill.objects.order_by("category", "name"),
        "opportunity": opportunity, "opportunities": Profile.OPPORTUNITIES,
        "query": query, "level": level, "levels": [(key, value[0]) for key, value in EXPERIENCE.items()],
        "group": groups.get(group.casefold(), group), "study_groups": sorted(groups.values(), key=str.casefold),
        "year": year, "study_years": [str(n) for n, _ in Profile._meta.get_field("study_year").choices],
        "institute": institute, "institutes": [str(n) for n in sorted(institutes)],
        "program": program, "programs": sorted(programs.items()),
        "admission": admission, "admissions": [str(n) for n in sorted(admissions, reverse=True)],
        "filtered": bool(selected or query or level or opportunity or group or year or institute or program or admission),
    }
