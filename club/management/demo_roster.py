import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.utils.text import slugify

from club.models import Contribution, Membership, Profile, Project, Skill


ROLES = {
    "web": ("Фронтенд-разработчик", ("frontend", "javascript", "react")),
    "api": ("Бэкенд-разработчик", ("backend", "python", "rest")),
    "db": ("Разработчик баз данных", ("sql", "postgresql", "modeling")),
    "alg": ("Разработчик алгоритмов", ("algorithms", "optimization", "python")),
    "ux": ("UX-исследователь", ("ux", "figma", "prototyping")),
    "design": ("Дизайнер интерфейсов и графики", ("design", "figma", "prototyping")),
    "qa": ("Тестировщик", ("testing", "git", "python")),
    "data": ("Аналитик данных", ("data-analysis", "pandas", "data-viz")),
    "ops": ("Инженер инфраструктуры", ("linux", "docker", "ci-cd")),
    "sensor": ("Разработчик электроники", ("electronics", "arduino", "cpp")),
    "cad": ("Конструктор макетов", ("cad", "3d", "prototyping")),
    "signals": ("Инженер по обработке сигналов", ("signals", "numerical", "python")),
    "cpp": ("Разработчик встроенных систем", ("cpp", "stm32", "electronics")),
    "audio": ("Звукодизайнер", ("signals", "design", "prototyping")),
    "game": ("Разработчик игр", ("unity", "csharp", "algorithms")),
    "model": ("Разработчик математических моделей", ("modeling", "numerical", "python")),
    "ml": ("Разработчик компьютерного зрения", ("cv", "ml", "python")),
    "nlp": ("Разработчик языковых моделей", ("nlp", "python", "algorithms")),
}


# Fictional second-year profiles, marked on the map as well as in the catalog.
MENTORS = {
    "Алёна Гурина · демо": ("М8О-201БВ-25", "qa", "Проверка сценариев", "Проверяю основные сценарии перед показом проекта."),
    "Ян Мелехов · демо": ("М8О-202БВ-25", "ops", "Сборка демоверсии", "Настраиваю воспроизводимый запуск для команды."),
    "Алла Озерова · демо": ("М8О-203БВ-25", "ux", "Проверка интерфейса", "Провожу пробный показ и собираю замечания к интерфейсу."),
    "Юрий Лапшин · демо": ("М8О-204БВ-25", "data", "Проверка данных", "Готовлю контрольные примеры и сверяю результаты."),
}


def read_fixture(filename):
    return json.loads((settings.BASE_DIR / "demo" / filename).read_text(encoding="utf-8"))


def seed_person(username, name, group, role_key, skills, opportunity="project"):
    role, slugs = ROLES[role_key]
    user, _ = get_user_model().objects.get_or_create(username=username, defaults={"password": make_password(None)})
    member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
    profile, created = Profile.objects.get_or_create(member=member, defaults={
        "name": name, "study_group": group, "desired_role": role,
        **{"seeks_" + key: key == opportunity for key, _ in Profile.SEEKING},
    })
    if created:
        profile.skills.set(skills[slug] for slug in slugs)
    elif profile.study_group == group.replace("БВ-", "Б-"):
        profile.study_group = group
        profile.save(update_fields=["study_group"])
    return profile, created


def seed_practice_team(team, profiles, skills):
    owner = profiles[team["members"][0]["name"]]
    project, created = Project.objects.get_or_create(owner=owner, title=team["title"], defaults={
        "description": "Учебный демопроект. " + team["description"],
    })
    substitutions = team.get("substitutions", {})
    stack = set()
    for student in team["members"]:
        role, slugs = ROLES[student["role"]]
        stack.update(slugs)
        name = student["name"]
        author = profiles[substitutions.get(name, name)]
        defaults = {"role": role, "text": student["story"]}
        # Upgrade only the original generated credit. Keep edits and project IDs.
        if name in substitutions and not Contribution.objects.filter(project=project, profile=author).exists():
            Contribution.objects.filter(project=project, profile=profiles[name], **defaults).update(profile=author)
        Contribution.objects.get_or_create(project=project, profile=author, defaults=defaults)
    if created:
        project.technologies.set(skills[slug] for slug in stack)
    for name in team.get("mentors", []):
        _, _, role, story = MENTORS[name]
        Contribution.objects.get_or_create(project=project, profile=profiles[name], defaults={"role": role, "text": story})


def seed_submitted_projects(profiles):
    for entry in read_fixture("submitted_projects.json"):
        owner = profiles[entry["members"][0]["name"]]
        repository = entry["repository_url"]
        project = Project.objects.filter(repository_url=repository).first()
        if project is None:
            project, _ = Project.objects.get_or_create(owner=owner, title=entry["title"], defaults={
                "description": entry["description"], "repository_url": repository,
            })
            if not project.repository_url:
                project.repository_url = repository
                project.save(update_fields=["repository_url"])
        for slug, label in entry["stack"].items():
            skill, _ = Skill.objects.get_or_create(slug=slug, defaults={"name": label})
            project.technologies.add(skill)
        for credit in entry["members"]:
            Contribution.objects.get_or_create(project=project, profile=profiles[credit["name"]],
                defaults={"role": credit["role"], "text": credit["text"]})


def seed_student_teams():
    teams = read_fixture("student_teams.json")
    for name in ("В А", "Petrov Ivan"):
        username = "demo-roster-" + slugify(f"М8О-101Б-26-{name}", allow_unicode=True)
        Profile.objects.filter(member__user__username=username, name=name).delete()
    skills = Skill.objects.in_bulk(field_name="slug")
    profiles = {}
    added = 0
    for team in teams:
        group = team["group"]
        # These private seed IDs predate the correction of Б to БВ.
        legacy_group = group.replace("БВ-", "Б-")
        for student in team["members"]:
            name = student["name"]
            username = "demo-roster-" + slugify(f"{legacy_group}-{name}", allow_unicode=True)
            profiles[name], created = seed_person(username, name, group, student["role"], skills,
                                                  student.get("opportunity", "project"))
            added += created
    for name, (group, role, _, _) in MENTORS.items():
        username = "demo-mentor-" + slugify(name, allow_unicode=True)
        profiles[name], created = seed_person(username, name, group, role, skills)
        # Only fictional mentors receive sample jobs. Reseeding respects subsequent profile edits.
        if created and name == "Алёна Гурина · демо":
            mentor = profiles[name]
            mentor.jobs.create(organization="Сбер", role="Инженер по тестированию", can_tell=True, is_primary=True)
            mentor.seeks_internship = True
            mentor.save(update_fields=["seeks_internship"])
        if created and name == "Юрий Лапшин · демо":
            mentor = profiles[name]
            mentor.jobs.create(organization="Сбер", role="Стажёр-аналитик", is_current=False)
            mentor.jobs.create(organization="Яндекс", role="Аналитик данных", can_refer=True, is_primary=True)
        added += created
    for team in teams:
        seed_practice_team(team, profiles, skills)
    seed_submitted_projects(profiles)
    return added
