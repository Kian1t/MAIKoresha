from django.db.models import Exists, OuterRef, Prefetch, Q

from club.models import Contribution, LinkedAccount, Membership, Project
from .models import TeamOpening


def published_projects():
    return Project.objects.filter(owner__member__is_active=True, owner__member__user__is_active=True).select_related("owner__member")


def author_links(path):
    return Prefetch(path, queryset=LinkedAccount.objects.only("member_id", "provider", "url"))


def project_cards(member):
    roles = TeamOpening.objects.filter(closed=False).prefetch_related("skills").order_by("pk")
    team = Contribution.objects.filter(project_id=OuterRef("pk"), profile__member=member)
    return published_projects().annotate(on_team=Exists(team)).prefetch_related(
        author_links("owner__member__linked_accounts"), Prefetch("openings", queryset=roles, to_attr="open_roles"),
    )


def attach_project_cards(profiles, member):
    """Share the same project card between its owner and its contributors."""
    by_project = {}
    people = {}
    for profile in profiles:
        people[profile.pk] = profile
        profile.preview_projects = []
        for credit in profile.contributions.all():
            by_project.setdefault(credit.project_id, set()).add(profile.pk)
    projects = list(project_cards(member).filter(Q(owner_id__in=people) | Q(pk__in=by_project)).order_by("-pk"))
    for project in sorted(projects, key=lambda item: not item.open_roles):
        participants = by_project.get(project.pk, set()) | {project.owner_id}
        for pk in participants & people.keys():
            people[pk].preview_projects.append(project)
    return projects


def recruitment_feed(member):
    if member.project_alerts == Membership.ProjectAlerts.OFF:
        return {"team_notices": [], "has_more_notices": False}
    roles = TeamOpening.objects.filter(closed=False, project__in=published_projects()).exclude(
        project__owner__member=member,
    ).exclude(project__contributions__profile__member=member)
    if member.project_alerts == Membership.ProjectAlerts.MATCH:
        roles = roles.filter(skills__profile__member=member).distinct()
    roles = roles.select_related("project__owner__member").prefetch_related("skills", author_links("project__owner__member__linked_accounts"))
    limit = 8
    latest = list(roles.order_by("-pk")[:limit + 1])
    return {"team_notices": [(role.project, role) for role in latest[:limit]], "has_more_notices": len(latest) > limit}
