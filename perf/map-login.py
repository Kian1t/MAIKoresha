"""Time a real code submission for the same existing member using local file-backed mail."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path.cwd()))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.conf import settings
from club.models import EmailCode, Membership, VerifiedEmail


def main():
    db = settings.DATABASES["default"]
    if (settings.PRODUCTION or not settings.DEMO_MODE or not db["NAME"].startswith("perf_") or
            db["HOST"] not in {"localhost", "127.0.0.1", "::1"}):
        raise RuntimeError("Use the local perf_* demo fixture")
    member = Membership.objects.get(user__username="demo-misha")
    results = []
    for _ in range(int(os.environ.get("PERF_REPEATS", "3"))):
        # Give this run its own confirmed address and untouched rate-limit history.
        address = f"perf-login-{uuid.uuid4().hex}@example.invalid"
        alias = VerifiedEmail.objects.create(member=member, kind="personal", address=address)
        try:
            env = dict(os.environ, PERF_LOGIN_EMAIL=address, PERF_LOGIN_ONLY="1")
            env.pop("PERF_SESSION", None)
            output = subprocess.check_output(["node", str(Path(__file__).with_name("map-browser.cjs"))], env=env)
            results.append(json.loads(output))
        finally:
            alias.delete()
            EmailCode.objects.filter(address=address).delete()
    phases = results[0]["loginNavigation"].keys()
    samples = [round(row["loginToStar"], 1) for row in results]
    print(json.dumps({"login_to_first_star_ms": median(samples), "samples": samples,
                      "navigation": {phase: round(median(row["loginNavigation"][phase] for row in results), 1)
                                     for phase in phases}}))


if __name__ == "__main__":
    main()
