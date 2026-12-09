"""Check the profile-to-map journey in Chromium using a private, pre-migration SQLite fixture."""
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(folder):
    os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", DJANGO_ENV="development", CLUB_DB_ENGINE="sqlite",
                      CLUB_DEMO="0", DJANGO_DB_PATH=str(Path(folder) / "careers.sqlite3"),
                      DJANGO_SECRET_KEY="ephemeral-test-database", DJANGO_ALLOWED_HOSTS="127.0.0.1,testserver")
    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.management import call_command
    from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
    from django.core.wsgi import get_wsgi_application
    from django.db import connection, connections
    from django.db.migrations.executor import MigrationExecutor
    from django.test import Client
    from club.models import Contribution, Membership, Profile, Project, Skill

    before = ("club", "0025_remove_hh")
    call_command("migrate", *before, verbosity=0)
    old = MigrationExecutor(connection).loader.project_state([before]).apps
    fixtures = []
    for i, width in enumerate((1440, 390, 320), 1):
        user = old.get_model("auth", "User").objects.create(username=f"author-{width}")
        member = old.get_model("club", "Membership").objects.create(user=user, is_active=True)
        owner = old.get_model("club", "Profile").objects.create(member=member, opportunity="internship",
            name=f"Анна {width} " + "Александровская" * 4, study_group=f"М8О-10{i}БВ-26")
        owner.jobs.create(organization="Сбербанк / МАИ", role="Практикант", start="2024-01-01", end="2024-11-01")
        fixtures.append({"width": width, "owner": owner.pk, "name": owner.name})
    call_command("migrate", verbosity=0)
    for i, data in enumerate(fixtures, 1):
        owner = Profile.objects.get(pk=data["owner"])
        owner.skills.add(Skill.objects.get(slug="python"))
        team = Project.objects.create(owner=owner, title=f"Спутник {i}", description="Студенческий проект")
        Contribution.objects.create(project=team, profile=owner, text="Бортовая электроника")
        data["project"] = team.pk
        people = {}
        for key, group in [("reader", f"М8О-20{i}БВ-25"), ("bridge", owner.study_group)]:
            user = get_user_model().objects.create_user(f"{key}-{i}")
            member = Membership.objects.create(user=user, is_active=True)
            people[key] = Profile.objects.create(member=member, name=f"{key} {i}", study_group=group)
        through = Project.objects.create(owner=people["reader"], title=f"Радиолиния {i}")
        Contribution.objects.create(project=through, profile=people["bridge"], text="Антенна")
        data["bridge"] = people["bridge"].pk
        for key, profile in [("author", owner), ("viewer", people["reader"])]:
            client = Client()
            client.force_login(profile.member.user)
            data[key] = client.cookies["sessionid"].value

    class Quiet(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    with ThreadedWSGIServer(("127.0.0.1", 0), Quiet) as server:
        server.set_app(StaticFilesHandler(get_wsgi_application()))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run(["node", str(ROOT / "perf/career-browser.cjs")], check=True,
                env={**os.environ, "PERF_ORIGIN": f"http://127.0.0.1:{server.server_port}",
                     "CAREER_FIXTURES": json.dumps(fixtures)})
        finally:
            server.shutdown()
            connections.close_all()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(folder)
