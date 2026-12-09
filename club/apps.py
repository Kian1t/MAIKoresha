from datetime import date

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Error, Tags, register
from django.core.exceptions import ImproperlyConfigured
from django.db.backends.signals import connection_created
from django.db.models import CharField, TextField, Transform

from .experience import month_index, total_months
from .groups import cohort, study_course


@register(Tags.security, deploy=True)
def mail_configuration(app_configs, **kwargs):
    if settings.PRODUCTION and (not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL
                                or settings.DEFAULT_FROM_EMAIL.endswith("@localhost")):
        return [Error("Configure SMTP_HOST and SMTP_FROM for code delivery.", id="club.E001")]
    return []


class Casefold(Transform):
    lookup_name = "casefold"
    function = "club_casefold"


class WorkMonths:
    def __init__(self):
        self.periods = []

    def step(self, start, end):
        if start is not None and end is not None:
            self.periods.append((month_index(date.fromisoformat(start)), month_index(date.fromisoformat(end))))

    def finalize(self):
        return total_months(self.periods)


def register_search_functions(sender, connection, **kwargs):
    if connection.vendor == "postgresql" and settings.PRODUCTION and connection.alias == "default":
        with connection.cursor() as cur:
            cur.execute("SELECT current_setting('maikoresha.instance', true)")
            if cur.fetchone()[0] != ("demo" if settings.DEMO_MODE else "main"):
                raise ImproperlyConfigured("PostgreSQL database marker maikoresha.instance differs from CLUB_DEMO.")
    if connection.vendor == "sqlite":
        connection.connection.create_function("club_casefold", 1, str.casefold, deterministic=True)
        connection.connection.create_function("club_map_cohort", 4, cohort, deterministic=True)
        connection.connection.create_aggregate("club_work_months", 2, WorkMonths)
        connection.connection.create_function("club_study_course", 2, study_course, deterministic=True)


class ClubConfig(AppConfig):
    name = "club"

    def ready(self):
        CharField.register_lookup(Casefold)
        TextField.register_lookup(Casefold)
        connection_created.connect(register_search_functions, dispatch_uid="club.sqlite_search")
