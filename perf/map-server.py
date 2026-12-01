"""Time map HTML, its initial JSON and the first JSON page on a local fixture."""
import json
import os
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

sys.path.insert(0, str(Path.cwd()))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client
from django.urls import reverse

from club.galaxies import region


def main():
    if settings.PRODUCTION or connection.settings_dict.get("HOST") not in {"", "localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Run on a local development fixture")
    client = Client(HTTP_HOST="localhost")
    user = get_user_model().objects.get(username="demo-misha")
    client.force_login(user)
    person = user.membership.profile
    scenarios = [
        ("home", reverse("home"), {}),
        ("region", reverse("star_page"), {"region": region(person)}),
        ("self_card", reverse("star_card", args=[person.pk]), {}),
    ]
    for label, path, params in scenarios:
        rows = []
        for i in range(8):
            durations = []

            def timed(execute, sql, args, many, ctx):
                start = perf_counter()
                try:
                    return execute(sql, args, many, ctx)
                finally:
                    durations.append((perf_counter() - start) * 1000)

            with connection.execute_wrapper(timed):
                start = perf_counter()
                result = client.get(path, params)
                elapsed = (perf_counter() - start) * 1000
            assert result.status_code == 200
            if i:
                rows.append(dict(ms=elapsed, sql_ms=sum(durations), queries=len(durations), bytes=len(result.content)))
        print(json.dumps({label: {key: round(median(row[key] for row in rows), 2) for key in rows[0]}}))


if __name__ == "__main__":
    main()
