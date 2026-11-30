from django.core.management.base import BaseCommand

from projects.covers import repository_thumbnail
from projects.recruitment import published_projects


class Command(BaseCommand):
    help = "Import cached repository covers for published projects without a manual cover."

    def add_arguments(self, parser):
        parser.add_argument("--refresh", action="store_true", help="Recheck repositories even if already cached.")

    def handle(self, *args, **options):
        repositories = set()
        found = 0
        for project in published_projects().filter(cover__isnull=True).order_by("pk").iterator():
            repository = project.repository
            if not repository or repository in repositories:
                continue
            repositories.add(repository)
            if repository_thumbnail(repository, refresh=options["refresh"]):
                found += 1
                self.stdout.write(f"{project.pk}: cover imported")
            else:
                self.stdout.write(f"{project.pk}: no cover available")
        self.stdout.write(f"Covers available for {found} of {len(repositories)} repositories.")
