from club.models import Skill


def gallery_search(projects, params):
    query = params.get("q", "").strip()[:150]
    words = query.casefold().split()
    selected = set(filter(None, params.getlist("skill")))
    recruiting = params.get("recruiting") == "1"
    choices = {}
    matches = []

    for project in projects:
        skills = {skill.slug: skill.name for skill in project.technologies.all()}
        for role in project.open_roles:
            skills.update((skill.slug, skill.name) for skill in role.skills.all())
        choices.update(skills)
        if (recruiting and not project.open_roles) or not selected.issubset(skills):
            continue
        if words:
            terms = [project.title, project.description, project.owner.name, project.owner.study_group,
                     *(role.role for role in project.open_roles), *skills, *skills.values()]
            text = " ".join(terms).casefold()
            if not all(word in text for word in words):
                continue
        matches.append(project)

    # Keep a selected filter removable when switching to a tab with no matching projects.
    missing = selected.difference(choices)
    if missing:
        choices.update(Skill.objects.filter(slug__in=missing).values_list("slug", "name"))
    filtered = bool(query or selected or recruiting)
    return {
        "projects": matches, "project_query": query, "selected": selected, "recruiting": recruiting,
        "skill_options": sorted(choices.items(), key=lambda item: item[1].casefold()),
        "filtered": filtered, "search_open": filtered or "search" in params,
    }
