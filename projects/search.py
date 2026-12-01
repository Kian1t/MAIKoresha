from django.db.models import Exists, OuterRef, Q

from club.models import Project, Skill
from .models import TeamOpening


PAGE_SIZE = 24


def gallery_search(projects, params, *, include_choices=True):
    query = params.get("q", "").strip()[:150]
    selected = set(filter(None, params.getlist("skill")))
    recruiting = params.get("recruiting") == "1"
    roles = TeamOpening.objects.filter(closed=False)
    stack = Project.technologies.through.objects.all()
    choices = []
    if include_choices:
        # Show all options for this tab, including selected filters that can be removed.
        options = Skill.objects.filter(
            Q(pk__in=projects.values("technologies")) |
            Q(pk__in=roles.filter(project__in=projects).values("skills")) | Q(slug__in=selected)
        )
        choices = sorted(options.values_list("slug", "name"), key=lambda item: item[1].casefold())
    if recruiting:
        projects = projects.filter(pk__in=roles.values("project_id"))
    if selected:
        skill_ids = list(Skill.objects.filter(slug__in=selected).values_list("pk", flat=True))
        if len(skill_ids) != len(selected):
            projects = projects.none()
        else:
            # A project matches when none of the requested skills is missing from both sources.
            project_id = OuterRef(OuterRef("pk"))
            missing = Skill.objects.filter(pk__in=skill_ids).exclude(
                Exists(stack.filter(project_id=project_id, skill_id=OuterRef("pk"))) |
                Exists(roles.filter(project_id=project_id, skills=OuterRef("pk")))
            )
            projects = projects.filter(~Exists(missing))
    for word in dict.fromkeys(query.casefold().split()):
        skills = Skill.objects.filter(Q(name__casefold__contains=word) | Q(slug__casefold__contains=word))
        matching_roles = roles.filter(Q(role__casefold__contains=word) | Q(skills__in=skills))
        projects = projects.filter(Q(title__casefold__contains=word) | Q(description__casefold__contains=word) |
                                   Q(owner__name__casefold__contains=word) | Q(owner__study_group__casefold__contains=word) |
                                   Q(pk__in=stack.filter(skill__in=skills).values("project_id")) |
                                   Q(pk__in=matching_roles.values("project_id")))

    count = projects.count()
    before = params.get("before", "")
    if before.isascii() and before.isdecimal() and len(before) <= 18:
        projects = projects.filter(pk__lt=int(before))
    page = list(projects.order_by("-pk")[:PAGE_SIZE + 1])
    next_query = ""
    if len(page) > PAGE_SIZE:
        page.pop()
        following = params.copy()
        following["before"] = page[-1].pk
        next_query = following.urlencode()
    filtered = bool(query or selected or recruiting)
    return {
        "projects": page, "project_count": count, "next_query": next_query, "project_query": query,
        "selected": selected, "recruiting": recruiting, "skill_options": choices,
        "filtered": filtered, "search_open": filtered or "search" in params,
    }
