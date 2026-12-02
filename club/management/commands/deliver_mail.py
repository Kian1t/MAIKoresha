import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from club.email_codes import deliver_next, expire_registration_passwords


class Command(BaseCommand):
    help = "Deliver email codes and account notifications."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Drain currently due jobs and exit.")

    def handle(self, *args, **options):
        next_cleanup = 0
        while True:
            if not options["once"]:
                close_old_connections()
            if time.monotonic() >= next_cleanup:
                expire_registration_passwords()
                next_cleanup = time.monotonic() + 60
            if not deliver_next():
                if options["once"]:
                    return
                time.sleep(2)
