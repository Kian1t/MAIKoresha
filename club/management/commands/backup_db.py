import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create and verify a consistent online SQLite backup."

    def add_arguments(self, parser):
        parser.add_argument("--directory", type=Path, help="Defaults to backups/ (main) or backups-demo/ beside the database.")

    def handle(self, *args, **options):
        source = Path(settings.DATABASES["default"]["NAME"]).resolve()
        directory = options["directory"] or source.parent / ("backups-demo" if settings.DEMO_MODE else "backups")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = directory / f"{source.stem}-{stamp}-{uuid4().hex[:8]}.sqlite3"
        temporary = None
        try:
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=directory, suffix=".partial", delete=False) as handle:
                    temporary = Path(handle.name)
                with closing(sqlite3.connect(temporary)) as snapshot:
                    live.backup(snapshot, pages=256)
                    if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise CommandError("SQLite backup failed integrity_check.")
                os.replace(temporary, target)
        except (sqlite3.Error, OSError) as exc:
            raise CommandError(f"Backup failed: {exc}") from exc
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        self.stdout.write(str(target))
