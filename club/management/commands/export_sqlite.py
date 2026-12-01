import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, models, transaction

from .import_sqlite import ARCHIVE, BASELINE, catalog, sqlite_connection, transfer_archive, transfer_table


class Command(BaseCommand):
    help = "Export current PostgreSQL data to a new SQLite file for rollback after writes."

    def add_arguments(self, parser):
        parser.add_argument("output", type=Path)
        parser.add_argument("--instance", required=True, choices=["main", "demo"])

    def handle(self, *args, **opts):
        output = opts["output"].resolve()
        instance = opts["instance"]
        if connection.vendor != "postgresql" or instance != ("demo" if settings.DEMO_MODE else "main"):
            raise CommandError("Wrong source instance.")
        if output.exists():
            raise CommandError("Choose a new SQLite filename.")
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False, suffix=".partial") as f:
            temp = Path(f.name)
        try:
            with sqlite_connection("rollback", temp) as target, transaction.atomic(), connection.cursor() as pg:
                pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                pg.execute("SELECT current_setting('maikoresha.instance', true), instance FROM club_sqlite_import")
                if pg.fetchall() != [(instance, instance)]:
                    raise CommandError("PostgreSQL environment marker mismatch.")
                call_command("migrate", database="rollback", verbosity=0, interactive=False, skip_checks=True)
                with transaction.atomic(using="rollback"), target.cursor() as dest:
                    for table in BASELINE:
                        dest.execute(f'DELETE FROM "{table}"')
                    for table, model in catalog().items():
                        transfer_table(model, "default", "rollback")
                        if isinstance(model._meta.pk, models.AutoField):
                            pg.execute("SELECT pg_get_serial_sequence(%s,%s)", [table, model._meta.pk.column])
                            seq = pg.fetchone()[0]
                            pg.execute(f"SELECT last_value, is_called FROM {seq}")
                            last, called = pg.fetchone()
                            if called or last > 1:
                                # An imported PG sequence may be positioned at its next unused ID.
                                dest.execute("DELETE FROM sqlite_sequence WHERE name=%s", [table])
                                dest.execute("INSERT INTO sqlite_sequence(name,seq) VALUES (%s,%s)",
                                             [table, last if called else last - 1])
                    dest.execute(f"""CREATE TABLE {ARCHIVE} (
                        id bigint PRIMARY KEY, created_at timestamp NOT NULL,
                        opening_id bigint NOT NULL REFERENCES projects_teamopening(id) ON DELETE CASCADE,
                        profile_id bigint NOT NULL REFERENCES club_profile(id) ON DELETE CASCADE)""")
                    transfer_archive(connection, target)
                    dest.execute("PRAGMA foreign_key_check")
                    if dest.fetchone():
                        raise CommandError("Broken reference in rollback export.")
                    dest.execute("PRAGMA integrity_check")
                    if dest.fetchall() != [("ok",)]:
                        raise CommandError("Invalid rollback export.")
            os.link(temp, output)
        finally:
            temp.unlink(missing_ok=True)
        return str(output)
