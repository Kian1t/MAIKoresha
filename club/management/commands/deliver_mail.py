import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from club.email_codes import deliver_next


class Command(BaseCommand):
    help = "Deliver queued sign-in and backup email codes."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Drain currently due jobs and exit.")

    def handle(self, *args, **options):
        while True:
            if not options["once"]:
                close_old_connections()
            if not deliver_next():
                if options["once"]:
                    return
                time.sleep(2)
