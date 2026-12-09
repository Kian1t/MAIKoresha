"""Weighted paths in published project teams and full study groups."""
from collections import defaultdict
from functools import cached_property

from django.db.models import Q
from django.urls import reverse

from projects.recruitment import published_projects
from . import galaxies
from .demo_portfolio import example_origin
from .groups import parse_group
from .models import Contribution
from .search import published_profiles

MAX_DISTANCE = 12
PAGE_SIZE = 18


def connection_options(params):
    mode = params.get("mode", "from")
    kind = params.get("type", "all")
    distance = params.get("distance", "1")
    person = params.get("person", "")
    valid = (mode in {"from", "via", "to"} and kind in {"all", "projects", "groups"}
             and distance.isascii() and distance.isdecimal() and len(distance) <= 2
             and 1 <= int(distance) <= MAX_DISTANCE)
    person_id = int(person) if person.isascii() and person.isdecimal() and len(person) <= 18 else None
    return {"mode": mode, "kind": kind, "distance": int(distance) if valid else 1,
            "person": person_id, "valid": valid}


def browse_connections(params, member):
    options = connection_options(params)
    origin = example_origin(params)
    if origin is None and member:
        origin = published_profiles().filter(member=member).values_list("pk", flat=True).first()
    if not origin or not options["valid"] or (options["mode"] != "from" and not options["person"]):
        return [], "", None
    return find_connections(origin, options["kind"], options["distance"], options["mode"], options["person"])


def project_teams(frontier, expanded):
    projects = published_projects().filter(
        Q(owner_id__in=frontier) | Q(contributions__profile_id__in=frontier)
    ).exclude(pk__in=expanded).order_by().values_list("pk", "owner_id").distinct()
    teams = {pk: {owner} for pk, owner in projects}
    credits = Contribution.objects.filter(project_id__in=teams, profile_id__in=published_profiles().values("pk"))
    for pk, person in credits.order_by().values_list("project_id", "profile_id"):
        teams[pk].add(person)
    expanded.update(teams)
    return teams


def study_groups(frontier, expanded):
    profiles = published_profiles().order_by()
    codes = profiles.filter(pk__in=frontier).values_list("study_group", flat=True).distinct()
    codes = {code for code in codes if code not in expanded and parse_group(code)}
    groups = defaultdict(set)
    for code, person in profiles.filter(study_group__in=codes).values_list("study_group", "pk"):
        groups[code].add(person)
    expanded.update(codes)
    return groups


class Neighbourhood:
    """Reuse complete project teams or groups across searches in a single via request."""

    def __init__(self, load):
        self.load = load
        self.loaded_people = set()
        self.loaded_buckets = set()
        self.by_person = defaultdict(dict)

    def __call__(self, frontier, expanded):
        missing = frontier - self.loaded_people
        if missing:
            for key, members in self.load(missing, self.loaded_buckets).items():
                for pk in members:
                    self.by_person[pk][key] = members
            self.loaded_people.update(missing)
        buckets = {key: members for pk in frontier for key, members in self.by_person[pk].items()
                   if key not in expanded}
        expanded.update(buckets)
        return buckets


class PathTree(dict):
    """Best representative plus a compact DAG of every equal-cost path."""
    def __init__(self, origin):
        super().__init__({origin: (0, 0, (origin,))})
        self.parents = {origin: {}}
        self._counts = {}

    def counts(self, target):
        if target in self._counts:
            return self._counts[target]
        parents = self.parents[target]
        if not parents:
            return {0: 1}
        counts = defaultdict(int)
        for parent, weight in parents.items():
            for projects, number in self.counts(parent).items():
                counts[projects + (weight == 1)] += number
        self._counts[target] = dict(counts)
        return self._counts[target]

    def variants(self, target):
        def walk(node, projects):
            if not self.parents[node]:
                yield (node,)
            for parent, weight in sorted(self.parents[node].items()):
                remaining = projects - (weight == 1)
                if remaining in self.counts(parent):
                    for prefix in walk(parent, remaining):
                        yield prefix + (node,)
        best = self[target]
        yield best
        for projects in sorted(self.counts(target), reverse=True):
            for path in walk(target, projects):
                if path != best[2]:
                    yield (best[0], -projects, path)

    def graph(self, target):
        nodes, edges, pending = set(), set(), [target]
        while pending:
            node = pending.pop()
            if node in nodes:
                continue
            nodes.add(node)
            for parent in self.parents[node]:
                edges.add((parent, node))
                pending.append(parent)
        return nodes, edges


class RouteFamily:
    def __init__(self, tree, target, prefix=(0, 0, ())):
        self.parts = [(tree, target, prefix)]

    @staticmethod
    def join(prefix, route):
        return prefix[0] + route[0], prefix[1] + route[1], prefix[2][:-1] + route[2]

    @property
    def best(self):
        return min(self.join(prefix, tree[target]) for tree, target, prefix in self.parts)

    def variants(self):
        # Merge lazy per-prefix iterators; never materialize an exponential list.
        from heapq import merge
        return merge(*(map(lambda route, p=prefix: self.join(p, route), tree.variants(target))
                       for tree, target, prefix in self.parts), key=lambda route: route[:2])

    @cached_property
    def graph(self):
        nodes, edges, count = set(), set(), 0
        for tree, target, prefix in self.parts:
            part_nodes, part_edges = tree.graph(target)
            nodes.update(part_nodes)
            nodes.update(prefix[2])
            edges.update(part_edges)
            edges.update(zip(prefix[2], prefix[2][1:]))
            count += sum(tree.counts(target).values())
        return nodes, edges, count


class RouteList(list):
    def __init__(self, families):
        self.families = families
        super().__init__(families[target].best for target in sorted(families))


def shortest_paths(origin, kind, limit, blocked=(), *, target=None, teams=project_teams, groups=study_groups):
    # Integer-weight Dijkstra. Finalize a whole cost layer before expanding its
    # teams/groups. One bucket expansion replaces all pairwise edges of a clique.
    paths = PathTree(origin)  # cost, negative project count, path
    settled = set(blocked)
    projects_seen, groups_seen = set(), set()
    for cost in range(limit):
        if target in paths:
            # Finish every cheaper layer: it may supply another equal-cost parent.
            limit = min(limit, paths[target][0])
            if cost >= limit:
                break
        frontier = {pk for pk, rank in paths.items() if rank[0] == cost and pk not in settled}
        if not frontier:
            continue
        settled.update(frontier)
        buckets = []
        if kind != "groups" and cost + 1 <= limit:
            buckets.extend((team, 1) for team in teams(frontier, projects_seen).values())
        if kind != "projects" and cost + 2 <= limit:
            buckets.extend((group, 2) for group in groups(frontier, groups_seen).values())
        for members, weight in buckets:
            parents = members & frontier
            parent = min((pk for pk in members if pk in frontier), key=paths.__getitem__)
            _, project_score, prefix = paths[parent]
            for person in members:
                if person in settled:
                    continue
                rank = (cost + weight, project_score - (weight == 1), prefix + (person,))
                if person not in paths or rank[0] < paths[person][0]:
                    paths.parents[person] = dict.fromkeys(parents, weight)
                elif rank[0] == paths[person][0]:
                    paths.parents[person].update(dict.fromkeys(parents, weight))
                if person not in paths or rank < paths[person]:
                    paths[person] = rank
    return paths


def find_connections(origin, kind, distance, mode="from", person=None):
    loaders = {"teams": Neighbourhood(project_teams), "groups": Neighbourhood(study_groups)} if mode == "via" else {}
    paths = shortest_paths(origin, kind, distance, target=person if mode != "from" else None, **loaders)
    prefix_route = None
    if mode == "to":
        return RouteList({person: RouteFamily(paths, person)} if person in paths else {}), "", None
    if mode == "via":
        if person not in paths:
            return RouteList({}), "mediator_unreachable", None
        prefix_route = paths[person]
        families = {}
        if prefix_route[0] == distance:
            return RouteList({}), "", prefix_route
        nearer = {origin, person}
        for prefix in paths.variants(person):
            onward = shortest_paths(person, kind, distance - prefix[0], blocked=prefix[2][:-1], **loaders)
            for pk, rank in onward.items():
                if pk in nearer:
                    continue
                # The circle contains exact-distance targets. One shorter legal
                # continuation rules out this target for all remaining prefixes.
                if prefix[0] + rank[0] < distance:
                    nearer.add(pk)
                    families.pop(pk, None)
                elif pk in families:
                    families[pk].parts.append((onward, pk, prefix))
                else:
                    families[pk] = RouteFamily(onward, pk, prefix)
        return RouteList(families), "", prefix_route
    return RouteList({pk: RouteFamily(paths, pk) for pk in paths if pk != origin and paths[pk][0] == distance}), "", None


def path_page(routes, member, kind, families=None):
    ids = {pk for _, _, path in routes for pk in path}
    family_edges = set()
    for _, _, path in routes:
        family = (families or {}).get(path[-1])
        if family:
            nodes, edges, _ = family.graph
            ids.update(nodes)
            family_edges.update(edges)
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
    # Serialize every edge in the DAG without listing every possible chain.
    edge_routes = [(0, 0, edge) for edge in sorted(family_edges)]
    for total, _, path in edge_routes + list(routes):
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
                family = (families or {}).get(path[-1])
                nodes, edges, count = family.graph if family else (set(path), set(zip(path, path[1:])), 1)
                output.append({"target": path[-1], "people": path, "steps": route_steps, "total": total,
                               "all_people": sorted(nodes), "all_steps": [f"{a}-{b}" for a, b in sorted(edges)], "path_count": str(count)})
    used_steps = {key for route in output for key in route["all_steps"]}
    used_people = {pk for route in output for pk in route["all_people"]}
    return {"routes": output, "steps": {key: steps[key] for key in used_steps},
            "people": [galaxies.star(profiles[pk], member) for pk in sorted(used_people)]}
