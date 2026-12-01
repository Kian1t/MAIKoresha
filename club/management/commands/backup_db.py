import os
import hashlib
import json
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create an online SQLite snapshot or a PostgreSQL custom-format dump."

    def add_arguments(self, parser):
        parser.add_argument("--directory", type=Path, help="Defaults to backups/ (main) or backups-demo/ beside the database.")

    def handle(self, *args, **options):
        db = settings.DATABASES["default"]
        postgres = db["ENGINE"] == "django.db.backends.postgresql"
        source = Path(db["NAME"])
        parent = settings.BASE_DIR if postgres else source.resolve().parent
        directory = options["directory"] or Path(os.getenv(
            "CLUB_BACKUP_DIR", parent / ("backups-demo" if settings.DEMO_MODE else "backups")
        ))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        instance = "demo" if settings.DEMO_MODE else "main"
        target = directory / f"{instance}-{stamp}-{uuid4().hex[:8]}.{'dump' if postgres else 'sqlite3'}"
        temporary = None
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=directory, suffix=".partial", delete=False) as handle:
                temporary = Path(handle.name)
            if postgres:
                env = {**os.environ, "PGHOST": db["HOST"], "PGPORT": str(db["PORT"]), "PGUSER": db["USER"],
                       "PGPASSWORD": db["PASSWORD"], "PGDATABASE": db["NAME"]}
                subprocess.run(["pg_dump", "--no-password", "--format=custom", "--file", temporary], env=env, check=True)
                subprocess.run(["pg_restore", "--list", temporary], stdout=subprocess.DEVNULL, check=True)
            else:
                with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as live:
                    self.sqlite_backup(live, temporary)
            with temporary.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            target.with_suffix(target.suffix + ".json").write_text(json.dumps({
                "instance": instance, "engine": "postgresql" if postgres else "sqlite", "sha256": digest,
            }) + "\n", encoding="utf-8")
            os.replace(temporary, target)
        except (sqlite3.Error, OSError, subprocess.CalledProcessError) as exc:
            raise CommandError(f"Backup failed: {exc}") from exc
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        self.stdout.write(str(target))

    @staticmethod
    def sqlite_backup(live, temporary):
        with closing(sqlite3.connect(temporary)) as snapshot:
            live.backup(snapshot, pages=256)
            if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise CommandError("SQLite backup failed integrity_check.")
