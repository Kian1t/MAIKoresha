from io import BytesIO

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.test import RequestFactory
from django.urls import resolve, reverse
from PIL import Image

from club.models import CachedThumbnail, Membership, Profile, Project, UploadedAvatar
from projects.models import ProjectCover


class Command(BaseCommand):
    help = "Check stored media and render representative club pages before opening traffic."

    @transaction.atomic
    def handle(self, *args, **options):
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
        for model in (UploadedAvatar, ProjectCover, CachedThumbnail):
            samples = model.objects.exclude(image=b"").order_by("pk").values_list("image", flat=True)[:3]
            for data in samples:
                with Image.open(BytesIO(bytes(data))) as image:
                    image.verify()
        member = Membership.objects.select_related("user").filter(is_active=True, user__is_active=True).first()
        paths = []
        if member:
            paths.extend([(reverse(name), {}) for name in ("home", "directory", "projects:index")])
            person = Profile.objects.filter(member__is_active=True, member__user__is_active=True).first()
            if person:
                paths += [(reverse("person", args=[person.pk]), {}), (reverse("directory"), {"q": person.name.upper()})]
            project = Project.objects.filter(owner__member__is_active=True, owner__member__user__is_active=True).first()
            if project:
                paths.append((reverse("projects:detail", args=[project.pk]), {}))
        for path, query in paths:
            req = RequestFactory().get(path, query, secure=True, HTTP_HOST=settings.ALLOWED_HOSTS[0])
            req.user, req.session = member.user, {}
            match = req.resolver_match = resolve(path)
            response = match.func(req, **match.kwargs)
            if response.status_code != 200:
                raise CommandError(f"Rendering {match.view_name} returned HTTP {response.status_code}.")
        self.stdout.write(f"Profiles: {Profile.objects.count()}, projects: {Project.objects.count()}, page checks: {len(paths)}")
