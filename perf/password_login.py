"""Time rejected sign-ins against synthetic accounts in a disposable Django test DB."""
import json
import random
from statistics import median, quantiles
from time import perf_counter

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.test import TestCase
from django.urls import reverse

from club.models import Membership, PasswordLoginAttempt, VerifiedEmail


class LoginTiming(TestCase):
    def test_failed_requests(self):
        labels = ["unknown", "passwordless", "argon2", "pbkdf2_sha256"]
        for label in labels[1:]:
            user = get_user_model().objects.create_user(label)
            if label != "passwordless":
                user.password = make_password("fixture correct password", hasher=label)
                user.save(update_fields=["password"])
            member = Membership.objects.create(user=user, is_active=True)
            VerifiedEmail.objects.create(member=member, kind="personal", address=f"{label}@example.org")
        samples = {label: [] for label in labels}
        rng = random.Random(37)
        for iteration in range(13):
            rng.shuffle(labels)
            for label in labels:
                # Only this synthetic test table is reset between samples.
                PasswordLoginAttempt.objects.all().delete()
                before = perf_counter()
                response = self.client.post(reverse("login"), {"email": f"{label}@example.org", "password": "fixture wrong password"})
                elapsed = 1000 * (perf_counter() - before)
                self.assertEqual(list(response.context["form"].non_field_errors()), ["Неверная личная почта или пароль."])
                if iteration:
                    samples[label].append(elapsed)
        print(json.dumps({label: {"median_ms": round(median(values), 1),
                                  "p95_ms": round(quantiles(values, n=20, method="inclusive")[18], 1)}
                          for label, values in samples.items()}))
