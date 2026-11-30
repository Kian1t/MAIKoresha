from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from club.models import Contribution, Membership, Profile, Project, Skill, VerifiedEmail
from projects.models import TeamOpening


# Only replace the original fictional labels when refreshing the demo.
DEMO_GROUPS = {"М8О · 1 курс": "М8О-103БВ-26", "М8О · 2 курс": "М8О-203БВ-25",
               "М8О-102": "М8О-102БВ-26", "М8О-301": "М8О-301БВ-24"}


def refresh_demo_group(profile, original):
    if profile.study_group == original:
        profile.study_group = DEMO_GROUPS[original]
        profile.save(update_fields=["study_group"])


EXAMPLES = {
    "demo-lera": {
        "group": "М8О · 1 курс", "skills": ["backend", "python"],
        "title": "Календарь учебной группы", "description": "Общий календарь пар и изменений в расписании.",
        "work": "Спроектировала таблицы занятий и написала обработку переносов.",
        "url": "/static/examples/group-calendar.html",
        "role": "Фронтенд-разработчик", "required_skills": ["react", "javascript"],
    },
    "demo-misha": {
        "group": "М8О · 2 курс", "skills": ["ml", "python"],
        "title": "Распознавание цифр", "description": "Учебная модель определяет рукописную цифру по изображению.",
        "work": "Подготовил выборку и сравнил, какие цифры модель чаще путает.",
        "url": "https://scikit-learn.org/stable/auto_examples/classification/plot_digits_classification.html",
        "role": "Разработчик на Python", "required_skills": ["python"],
    },
}


class Command(BaseCommand):
    help = "Create two fictional members in the isolated local demo database."

    def add_arguments(self, parser):
        parser.add_argument("--origin", default="http://127.0.0.1:8078", help="Адрес локального демо")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO_MODE:
            raise CommandError("Для локального демо включите DJANGO_DEBUG=1 и CLUB_DEMO=1.")
        for username, name in {"demo-lera": "Лера Соколова", "demo-misha": "Миша Волков"}.items():
            sample = EXAMPLES[username]
            user, created = get_user_model().objects.get_or_create(username=username)
            if created:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
            VerifiedEmail.objects.get_or_create(member=member, kind="mai", defaults={
                "address": f"{username}@{settings.MAI_EMAIL_DOMAIN}",
            })
            profile, created = Profile.objects.get_or_create(member=member, defaults={
                "name": name, "study_group": DEMO_GROUPS[sample["group"]],
            })
            if profile.telegram_username == "telegram":
                # The original sample pointed to the official announcements channel.
                profile.telegram_username = ""
                profile.save(update_fields=["telegram_username"])
                if not member.linked_accounts.filter(provider="telegram").exists():
                    member.show_telegram = False
                    member.save(update_fields=["show_telegram"])
            refresh_demo_group(profile, sample["group"])
            if created:
                profile.skills.set(Skill.objects.filter(slug__in=sample["skills"]))
                url = sample["url"]
                if url.startswith("/"):
                    url = options["origin"].rstrip("/") + url
                project = Project.objects.create(owner=profile, title=sample["title"], description=sample["description"], result_url=url)
                Contribution.objects.create(project=project, profile=profile, text=sample["work"])
            project = profile.owned_projects.filter(title=sample["title"]).first()
            if project and not project.openings.exists():
                opening = TeamOpening.objects.create(project=project, role=sample["role"])
                opening.skills.set(Skill.objects.filter(slug__in=sample["required_skills"]))
        for number, (name, group, year, skill) in enumerate([
            ("Ника Орлова", "М8О · 1 курс", 1, "figma"),
            ("Илья Романов", "М8О · 1 курс", 1, "cpp"),
            ("Саша Миронов", "М8О · 1 курс", 1, "sql"),
            ("Аня Лисова", "М8О-102", 1, "python"),
            ("Макс Левин", "М8О-102", 1, "go"),
            ("Женя Ветрова", "М8О · 2 курс", 2, "react"),
            ("Кирилл Громов", "М8О · 2 курс", 2, "django"),
            ("Оля Нестерова", "М8О-301", 3, "pytorch"),
            ("Тимур Серов", "М8О-301", 3, "linux"),
        ], start=1):
            user, _ = get_user_model().objects.get_or_create(username=f"demo-star-{number}")
            member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
            profile, created = Profile.objects.get_or_create(member=member, defaults={
                "name": name, "study_group": DEMO_GROUPS[group],
            })
            refresh_demo_group(profile, group)
            if created:
                profile.skills.add(Skill.objects.get(slug=skill))
        self.stdout.write(self.style.SUCCESS("Демонстрационные участники готовы."))
