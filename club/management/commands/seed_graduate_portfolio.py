from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from club.demo_portfolio import ARCHIVE, COURSE, EXAMPLE, GRADUATE, REPOSITORY, STUDENT
from club.map_connections import find_connections
from club.models import Contribution, Membership, Profile, Project, Skill, UploadedAvatar, WorkExperience
from club.thumbnails import digest
from projects.models import ProjectCover


class Command(BaseCommand):
    help = "Add the graduate portfolio and its example map connection to the isolated demo."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO_MODE:
            raise CommandError("Команда доступна только в демобазе.")
        student = Profile.objects.filter(member__user__username=STUDENT, member__is_active=True,
                                         member__user__is_active=True).first()
        if not student:
            raise CommandError("В демобазе отсутствует исходный демопрофиль Саввы Вершкова.")

        user, _ = get_user_model().objects.get_or_create(username=GRADUATE, defaults={"password": make_password(None)})
        member, _ = Membership.objects.get_or_create(user=user, defaults={
            "is_active": True, "show_telegram": True, "show_github": True, "avatar_source": "upload",
        })
        graduate, _ = Profile.objects.get_or_create(member=member, defaults={
            "name": "Максим Сысоев", "is_graduate": True, "map_photo": True,
            "github_url": "https://github.com/Maxsmile123", "telegram_username": "MASysoev",
        })
        # Snapshot of the public GitHub photo. Public links do not grant an OAuth identity.
        assets = Path(settings.BASE_DIR) / "club/data/graduate_portfolio"
        UploadedAvatar.objects.get_or_create(member=member, defaults={"image": (assets / "avatar.jpg").read_bytes()})
        WorkExperience.objects.get_or_create(profile=graduate, organization="Т-Банк", role="SRE Lead", defaults={
            "is_current": True, "is_primary": True, "is_visible": True, "description": "Ранее работал в Яндексе.",
        })
        skills = Skill.objects.in_bulk(field_name="slug")
        for slug, name, category in [
            ("bash", "Bash", "Инструменты разработки"), ("kafka", "Apache Kafka", "Данные и базы"),
            ("data-structures", "Структуры данных", "Математика и моделирование"),
            ("cmake", "CMake", "Инструменты разработки"), ("googletest", "GoogleTest", "Инструменты разработки"),
        ]:
            skill = Skill.objects.filter(name__iexact=name).order_by("pk").first()
            if skill is None:
                skill, _ = Skill.objects.get_or_create(slug=slug, defaults={"name": name, "category": category})
            skills[slug] = skill
        graduate.skills.add(*(skills[k] for k in ("cpp", "c", "python", "linux", "bash", "kafka", "algorithms", "data-structures")))
        course, _ = Project.objects.get_or_create(owner=graduate, title=COURSE, defaults={
            "description": "Авторский семинарский курс, основанный на лекциях по алгоритмам и структурам данных в МАИ. "
                           "В репозитории собраны задачи, инструкции по сдаче через CI и материалы по стилю кода.",
            "repository_url": REPOSITORY,
        })
        course.technologies.add(skills["cpp"], skills["cmake"], skills["googletest"])
        Contribution.objects.get_or_create(project=course, profile=graduate, defaults={
            "role": "Автор курса", "text": "Автор курса и учебных материалов.",
        })
        # Cover uses the illustration from tasks/tree/bst/images/image.png in the course repository.
        cover = (assets / "course.webp").read_bytes()
        ProjectCover.objects.get_or_create(project=course, defaults={"image": cover, "digest": digest(cover)})
        archive, _ = Project.objects.get_or_create(owner=graduate, title=ARCHIVE, defaults={
            "description": "Ранний Java-репозиторий Максима Сысоева, созданный в декабре 2020 года.",
        })
        archive.technologies.add(skills["java"])
        example, _ = Project.objects.get_or_create(owner=student, title=EXAMPLE, defaults={
            "description": "Учебный пример для показа карты МАИ. Савва Вершков и Максим Сысоев добавлены "
                           "в одну демокоманду, чтобы показать прямую связь через общий проект.",
        })
        for person in (student, graduate):
            Contribution.objects.get_or_create(project=example, profile=person, defaults={"role": "Участник учебного примера"})
        routes, _, _ = find_connections(student.pk, "projects", 1, "to", graduate.pk)
        if not any(total == 1 and list(path) == [student.pk, graduate.pk] for total, _, path in routes):
            raise CommandError("Не удалось подтвердить прямой путь от Саввы к Максиму.")
        self.stdout.write(f"Graduate /people/{graduate.pk}/; course /projects/{course.pk}/; archive /projects/{archive.pk}/; "
                          f"example /projects/{example.pk}/; verified one handshake from /people/{student.pk}/.")
