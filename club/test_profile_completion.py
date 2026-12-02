from django.contrib.auth import get_user_model
from django.test import TestCase, RequestFactory
from django.contrib.sessions.middleware import SessionMiddleware
from django.urls import reverse

from .forms import ProfileForm
from .models import Membership, Profile, Skill
from .signin import enter_account


class ProfileCompletionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("new-student")
        self.member = Membership.objects.create(user=self.user, is_active=True)
        self.client.force_login(self.user)

    def test_existing_session_cannot_open_map_or_directory_without_identity(self):
        for route in ("home", "directory", "initial_sky"):
            self.assertRedirects(self.client.get(reverse(route)), reverse("complete_profile"))
        response = self.client.get(reverse("complete_profile"))
        self.assertEqual(list(response.context["form"].fields), ["name", "study_group"])
        self.assertFalse(Profile.objects.filter(member=self.member).exists())

    def test_completion_without_skills_creates_own_star_and_directory_entry(self):
        response = self.client.post(reverse("complete_profile"), {"name": "Анна Ли", "study_group": "М8О-103БВ-26"})
        self.assertRedirects(response, reverse("home"))
        profile = self.member.profile
        self.assertFalse(profile.skills.exists())
        sky = self.client.get(reverse("initial_sky")).json()
        self.assertTrue(any(person["id"] == profile.pk and person["self"] for person in sky["people"]))
        self.assertContains(self.client.get(reverse("directory")), "Анна Ли")
        self.assertRedirects(self.client.get(reverse("complete_profile")), reverse("home"))

    def test_incomplete_profile_requires_both_fields_and_preserves_existing_data(self):
        profile = Profile.objects.create(member=self.member, name="Анна Ли", desired_role="Разработчик")
        profile.skills.add(Skill.objects.first())
        for data in ({"name": "", "study_group": "М8О-103БВ-26"}, {"name": "Анна Ли", "study_group": ""},
                     {"name": "Анна Ли", "study_group": "не группа"}):
            self.assertEqual(self.client.post(reverse("complete_profile"), data).status_code, 200)
            self.assertRedirects(self.client.get(reverse("home")), reverse("complete_profile"))
        self.client.post(reverse("complete_profile"), {"name": "Анна Ли", "study_group": "М8О-103БВ-26"})
        profile.refresh_from_db()
        self.assertEqual(profile.desired_role, "Разработчик")
        self.assertEqual(profile.skills.count(), 1)
        self.assertEqual(Profile.objects.filter(member=self.member).count(), 1)

    def test_settings_allow_empty_skills_and_removing_last_skill(self):
        profile = Profile.objects.create(member=self.member, name="Анна Ли", study_group="М8О-103БВ-26")
        profile.skills.add(Skill.objects.first())
        form = ProfileForm({"name": profile.name, "study_group": profile.study_group}, instance=profile, member=self.member)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.fields["skills"].required)
        self.assertRedirects(self.client.post(reverse("edit_profile") + "?section=settings", {
            "name": profile.name, "study_group": profile.study_group,
        }), reverse("edit_profile") + "?section=settings")
        self.assertFalse(profile.skills.exists())

    def test_signin_routes_incomplete_accounts_to_completion(self):
        request = RequestFactory().get("/login/")
        SessionMiddleware(lambda request: None).process_request(request)
        request.session.save()
        self.assertEqual(enter_account(request, self.member).url, reverse("complete_profile"))
        Profile.objects.create(member=self.member, name="Анна Ли", study_group="М8О-103БВ-26")
        self.assertEqual(enter_account(request, self.member).url, reverse("home"))
