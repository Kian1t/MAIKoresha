from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from club.management.demo_roster import seed_student_teams
from club.models import Membership, Profile, VerifiedEmail


# Match the original seeds by both account and name. A member can have the same display name.
OLD_SAMPLES = {
    "demo-lera": "Лера Соколова",
    "demo-star-1": "Ника Орлова", "demo-star-2": "Илья Романов", "demo-star-3": "Саша Миронов",
    "demo-star-4": "Аня Лисова", "demo-star-5": "Макс Левин", "demo-star-6": "Женя Ветрова",
    "demo-star-7": "Кирилл Громов", "demo-star-8": "Оля Нестерова", "demo-star-9": "Тимур Серов",
}


class Command(BaseCommand):
    help = "Populate the isolated demo with the supplied student roster."

    def add_arguments(self, parser):
        parser.add_argument("--origin", help="Совместимость со старыми командами запуска")

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.PRODUCTION or not settings.DEMO_MODE:
            raise CommandError("Для локального демо включите DJANGO_DEBUG=1 и CLUB_DEMO=1.")
        for username, name in OLD_SAMPLES.items():
            Profile.objects.filter(member__user__username=username, name=name).delete()
        for username in ("demo-misha", "demo-lera"):
            user, _ = get_user_model().objects.get_or_create(username=username, defaults={"password": make_password(None)})
            member, _ = Membership.objects.get_or_create(user=user, defaults={"is_active": True})
            VerifiedEmail.objects.get_or_create(member=member, kind="mai", defaults={
                "address": f"{username}@{settings.MAI_EMAIL_DOMAIN}",
            })
            if username == "demo-misha":
                profile, _ = Profile.objects.get_or_create(member=member, defaults={
                    "name": "Миша Волков", "study_group": "М8О-103БВ-26",
                })
                if profile.study_group != "М8О-103БВ-26" or profile.is_graduate:
                    profile.study_group = "М8О-103БВ-26"
                    profile.is_graduate = False
                    profile.graduation_year = None
                    profile.save(update_fields=["study_group", "is_graduate", "graduation_year"])
        added = seed_student_teams()
        self.stdout.write(self.style.SUCCESS(f"Добавлено профилей из списка групп: {added}."))
