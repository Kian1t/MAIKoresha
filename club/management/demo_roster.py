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


def seed_student_teams():
    teams = json.loads((settings.BASE_DIR / "demo" / "student_teams.json").read_text(encoding="utf-8"))
    # Older demo databases can still contain these two withdrawn roster entries.
    for name in ("В А", "Petrov Ivan"):
        username = "demo-roster-" + slugify(f"М8О-101Б-26-{name}", allow_unicode=True)
        Profile.objects.filter(member__user__username=username, name=name).delete()
    skills = Skill.objects.in_bulk(field_name="slug")
    users = get_user_model().objects
    added = 0
    for team in teams:
        owner = None
        newcomers = []
        stack = set()
        for student in team["members"]:
            name, group = student["name"], team["group"]
            role, slugs = ROLES[student["role"]]
            stack.update(slugs)
            username = "demo-roster-" + slugify(f"{group}-{name}", allow_unicode=True)
            user, _ = users.get_or_create(username=username, defaults={"password": make_password(None)})
            member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
            profile, created = Profile.objects.get_or_create(member=member, defaults={
                "name": name, "study_group": group, "desired_role": role,
                "opportunity": student.get("opportunity", "project"),
            })
            if owner is None:
                owner = profile
            if created:
                profile.skills.set(skills[slug] for slug in slugs)
                newcomers.append((profile, role, student["story"]))
        if not newcomers:
            continue
        project, created = Project.objects.get_or_create(owner=owner, title=team["title"], defaults={
            "description": "Учебный демопроект. " + team["description"],
        })
        if created:
            project.technologies.set(skills[slug] for slug in stack)
        Contribution.objects.bulk_create([
            Contribution(profile=profile, project=project, role=role, text=story)
            for profile, role, story in newcomers
        ])
        added += len(newcomers)
    return added
