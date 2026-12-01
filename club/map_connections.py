"""Weighted paths in published project teams and full study groups."""
from collections import defaultdict

from django.db.models import Q
from django.urls import reverse

from projects.recruitment import published_projects
from . import galaxies
from .groups import parse_group
from .models import Contribution
from .search import published_profiles

MAX_DISTANCE = 12
PAGE_SIZE = 18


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


def shortest_paths(origin, kind, limit, blocked=()):
    # Integer-weight Dijkstra. Finalize a whole cost layer before expanding its
    # teams/groups. One bucket expansion replaces all pairwise edges of a clique.
    paths = {origin: (0, 0, (origin,))}  # cost, negative project count, path
    settled = set(blocked)
    projects_seen, groups_seen = set(), set()
    for cost in range(limit + 1):
        frontier = {pk for pk, rank in paths.items() if rank[0] == cost and pk not in settled}
        if not frontier:
            continue
        settled.update(frontier)
        buckets = []
        if kind != "groups" and cost + 1 <= limit:
            buckets.extend((team, 1) for team in project_teams(frontier, projects_seen))
        if kind != "projects" and cost + 2 <= limit:
            buckets.extend((group, 2) for group in study_groups(frontier, groups_seen))
        for members, weight in buckets:
            parent = min((pk for pk in members if pk in frontier), key=paths.__getitem__)
            _, project_score, prefix = paths[parent]
            for person in members:
                if person in settled:
                    continue
                rank = (cost + weight, project_score - (weight == 1), prefix + (person,))
                if person not in paths or rank < paths[person]:
                    paths[person] = rank
    return paths


def find_connections(origin, kind, distance, mode="from", person=None):
    paths = shortest_paths(origin, kind, distance)
    prefix_route = None
    if mode == "to":
        return ([paths[person]] if person in paths else []), "", None
    if mode == "via":
        if person not in paths:
            return [], "mediator_unreachable", None
        prefix_route = paths[person]
        prefix_cost, prefix_score, prefix = prefix_route
        onward = shortest_paths(person, kind, distance - prefix_cost, blocked=prefix[:-1])
        paths = {pk: (prefix_cost + cost, prefix_score + score, prefix[:-1] + path)
                 for pk, (cost, score, path) in onward.items() if pk != person}
    return [rank for pk, rank in sorted(paths.items()) if pk != origin and rank[0] == distance], "", prefix_route


def path_page(routes, member, kind):
    ids = {pk for _, _, path in routes for pk in path}
    profiles = galaxies.map_profiles().filter(pk__in=ids).in_bulk()
    # Fetch reasons once per response, including both reasons for mixed edges.
    projects = published_projects().filter(
        Q(owner_id__in=ids) | Q(contributions__profile_id__in=ids)
    ).order_by("title", "pk").values("pk", "title", "owner_id").distinct()
    project_info = {}
    memberships = defaultdict(set)
    for project in projects:
        pk = project["pk"]
        project_info[pk] = {"title": project["title"], "url": reverse("projects:detail", args=[pk])}
        if project["owner_id"] in profiles:
            memberships[project["owner_id"]].add(pk)
    for pk, person in Contribution.objects.filter(project_id__in=project_info, profile_id__in=ids).values_list("project_id", "profile_id"):
        memberships[person].add(pk)
    steps, output = {}, []
    for total, _, path in routes:
        if not all(pk in profiles for pk in path):
            continue
        route_steps = []
        for source, target in zip(path, path[1:]):
            key = f"{source}-{target}"
            if key not in steps:
                a, b = profiles[source], profiles[target]
                group = a.study_group if a.study_group == b.study_group and a.group_info else ""
                shared = memberships[source] & memberships[target]
                projects = [data for pk, data in project_info.items() if pk in shared]
                allowed_project = projects and kind != "groups"
                allowed_group = group and kind != "projects"
                if not allowed_project and not allowed_group:
                    break
                steps[key] = {"source": source, "target": target, "projects": projects,
                              "group": group, "cost": 1 if allowed_project else 2}
            route_steps.append(key)
        else:
            if sum(steps[key]["cost"] for key in route_steps) == total:
                output.append({"target": path[-1], "people": path, "steps": route_steps, "total": total})
    used_steps = {key for route in output for key in route["steps"]}
    used_people = {pk for route in output for pk in route["people"]}
    return {"routes": output, "steps": {key: steps[key] for key in used_steps},
            "people": [galaxies.star(profiles[pk], member) for pk in sorted(used_people)]}
