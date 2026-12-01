from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from club.models import Contribution, Membership, Profile, Project, Skill, VerifiedEmail
from projects.models import TeamOpening


class Command(BaseCommand):
    help = "Create an isolated sample team spanning two courses and two graduating classes."

    @transaction.atomic
    def handle(self, *args, **options):
        database = Path(settings.DATABASES["default"]["NAME"]).resolve()
        if settings.DB_ENGINE != "sqlite" or settings.PRODUCTION or not settings.DEMO_MODE or database in {
            (settings.BASE_DIR / filename).resolve() for filename in ("db.sqlite3", "demo.sqlite3")
        }:
            raise CommandError("Укажите отдельную DJANGO_DEMO_DB_PATH и включите локальный деморежим.")
        if Profile.objects.exclude(member__user__username__startswith="map-demo-").exists():
            raise CommandError("В выбранной базе уже есть профили другого каталога.")
        samples = [
            ("lead", "Наставник проекта", "М8О-401БВ-20", 2024, "python"),
            ("web", "Разработчик интерфейса", "М8О-101БВ-26", None, "react"),
            ("data", "Инженер данных", "М8О-202БВ-25", None, "sql"),
            ("peer", "Выпускник команды", "", 2024, "python"),
            ("alum", "Выпускница лаборатории", "", 2023, "sql"),
        ]
        people = []
        for key, name, group, year, skill in samples:
            username = "map-demo-" + key
            user, created = get_user_model().objects.get_or_create(username=username)
            if created:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
            VerifiedEmail.objects.get_or_create(member=member, kind="mai", defaults={
                "address": f"{username}@{settings.MAI_EMAIL_DOMAIN}"})
            person, _ = Profile.objects.get_or_create(member=member, defaults={
                "name": name, "study_group": group, "is_graduate": bool(year), "graduation_year": year,
                "opportunity": "project" if key == "data" else ""})
            if group and person.study_group == group.replace("БВ-", "Б-"):
                person.study_group = group
                person.save(update_fields=["study_group"])
            person.skills.add(*Skill.objects.filter(slug=skill))
            people.append(person)
        project, _ = Project.objects.get_or_create(owner=people[0], title="Атлас кампуса",
            defaults={"description": "Учебная команда строит интерактивную карту корпусов МАИ."})
        for person in people[1:3]:
            Contribution.objects.get_or_create(project=project, profile=person, defaults={"text": person.name})
        TeamOpening.objects.get_or_create(project=project, role="Дизайнер интерфейса")
        self.stdout.write(f"Проект «{project.title}» готов. Вход выпускника: map-demo-lead@{settings.MAI_EMAIL_DOMAIN}.")
