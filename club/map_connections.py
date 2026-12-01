"""Shortest paths in the club's published project teams and study groups."""
from collections import defaultdict

from django.db.models import Q
from django.urls import reverse

from projects.recruitment import published_projects
from . import galaxies
from .groups import parse_group
from .models import Contribution
from .search import published_profiles


def project_teams(frontier, expanded):
    projects = published_projects().filter(
        Q(owner_id__in=frontier) | Q(contributions__profile_id__in=frontier)
    ).exclude(pk__in=expanded).order_by().values_list("pk", "owner_id").distinct()
    teams = {pk: {owner} for pk, owner in projects}
    credits = Contribution.objects.filter(project_id__in=teams, profile_id__in=published_profiles().values("pk"))
    for pk, person in credits.order_by().values_list("project_id", "profile_id"):
        teams[pk].add(person)
    expanded.update(teams)
    return teams.values()


def study_groups(frontier, expanded):
    profiles = published_profiles().order_by()
    codes = profiles.filter(pk__in=frontier).values_list("study_group", flat=True).distinct()
    codes = {code for code in codes if code not in expanded and parse_group(code)}
    groups = defaultdict(set)
    for code, person in profiles.filter(study_group__in=codes).values_list("study_group", "pk"):
        groups[code].add(person)
    expanded.update(codes)
    return groups.values()


def find_connections(origin, kind, distance, target):
    """Finish each BFS layer before selecting a path. Expand a team/group once."""
    frontier = {origin: 0}  # Maximum number of project steps among shortest paths.
    parents = {origin: None}
    projects_seen, groups_seen = set(), set()
    for _ in range(3 if target else distance):
        next_layer = {}
        buckets = []
        if kind != "groups":
            buckets.extend((team, 1) for team in project_teams(frontier, projects_seen))
        if kind != "projects":
            buckets.extend((group, 0) for group in study_groups(frontier, groups_seen))
        for members, project_step in buckets:
            # Every pair in a bucket shares a reason. The strongest predecessor
            # works for every new member, without constructing the whole clique.
            predecessors = (pk for pk in members if pk in frontier)
            parent = max(predecessors, key=lambda pk: (frontier[pk], -pk))
            rank = (frontier[parent] + project_step, -parent)
            for person in members:
                if person not in parents and (person not in next_layer or rank > next_layer[person]):
                    next_layer[person] = rank
        frontier = {pk: score for pk, (score, _) in next_layer.items()}
        parents.update((pk, -neg_parent) for pk, (_, neg_parent) in next_layer.items())
        if target in frontier or not frontier:
            break
    if target is None:
        return {"members": sorted(frontier), "project_neighbors": sorted(
            pk for pk, score in frontier.items() if distance == 1 and score)}
    path = []
    if target in parents:
        current = target
        while current is not None:
            path.append(current)
            current = parents[current]
    return list(reversed(path))


def path_details(path, member, kind):
    profiles = galaxies.map_profiles().filter(pk__in=path).in_bulk()
    if not all(pk in profiles for pk in path):
        return {"people": [], "steps": []}
    steps = []
    for source, dest in zip(path, path[1:]):
        a, b = profiles[source], profiles[dest]
        group = a.study_group if kind != "projects" and a.study_group == b.study_group and a.group_info else ""
        projects = []
        if kind != "groups":
            shared = galaxies.works(a).filter(Q(owner=b) | Q(contributions__profile=b))
            projects = [{"title": title, "url": reverse("projects:detail", args=[pk])}
                        for pk, title in shared.order_by("title", "pk").values_list("pk", "title")]
        if not group and not projects:  # Membership changed during the request.
            return {"people": [], "steps": []}
        steps.append({"source": source, "target": dest, "projects": projects, "group": group})
    return {"people": [galaxies.star(profiles[pk], member) for pk in path], "steps": steps}
