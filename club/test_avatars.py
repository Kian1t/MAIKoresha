from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .galaxies import region
from .models import Membership, Profile, UploadedAvatar


class AvatarTests(TestCase):
    def setUp(self):
        self.owner = Membership.objects.create(user=get_user_model().objects.create_user("owner"), is_active=True)
        self.viewer = Membership.objects.create(user=get_user_model().objects.create_user("viewer"), is_active=True)
        self.profile = Profile.objects.create(member=self.owner, name="Участник", study_group="М8О-101Б-26")
        self.client.force_login(self.owner.user)
        self.public = reverse("person", args=[self.profile.pk])
        self.uploaded = reverse("uploaded_avatar", args=[self.owner.pk])

    def link(self, provider, public=True):
        return self.owner.linked_accounts.create(provider=provider, external_id="123",
            url="https://example.org/profile" if public else "", details={"photo": f"https://example.org/{provider}.jpg"})

    def choose(self, source, **fields):
        response = self.client.post(reverse("set_avatar"), {"avatar_source": source, **fields})
        self.assertRedirects(response, reverse("edit_profile") + "?section=settings#avatar", fetch_redirect_response=False)
        self.owner.refresh_from_db()

    def test_auto_manual_and_missing_photos(self):
        hh = self.link("hh", public=False)
        self.assertNotContains(self.client.get(self.public), hh.photo)
        git = self.link("github")
        tg = self.link("telegram")
        self.assertContains(self.client.get(self.public), git.photo)
        thumb = Membership.objects.get(pk=self.owner.pk).thumbnail_url
        for route in [reverse("home"), reverse("directory")]:
            self.assertContains(self.client.get(route), thumb)
        self.choose("hh")
        self.assertContains(self.client.get(self.public), hh.photo)
        self.choose("telegram")
        self.assertContains(self.client.get(self.public), tg.photo)
        tg.details["photo"] = "https://example.org/new.jpg"
        tg.save()
        self.assertContains(self.client.get(self.public), tg.photo)
        self.client.post(reverse("telegram_disconnect"))
        self.assertNotContains(self.client.get(self.public), git.photo)
        self.choose("telegram")
        self.assertEqual(self.owner.avatar_source, "initials")
        self.choose("auto")
        self.assertContains(self.client.get(self.public), git.photo)

    def test_custom_upload_and_visibility_after_switch(self):
        buffer = BytesIO()
        Image.new("RGB", (850, 700), "red").save(buffer, "PNG")
        self.choose("upload", photo=SimpleUploadedFile("test.png", buffer.getvalue(), "image/png"))
        self.link("github")
        self.client.force_login(self.viewer.user)
        self.assertContains(self.client.get(self.public), self.uploaded)
        result = self.client.get(self.uploaded)
        self.assertEqual(result["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(result.content)) as image:
            self.assertEqual(image.size, (512, 512))
        thumb = Membership.objects.get(pk=self.owner.pk).thumbnail_url
        small = self.client.get(thumb)
        self.assertEqual(small["Content-Type"], "image/webp")
        self.assertEqual(Image.open(BytesIO(small.content)).size, (64, 64))
        self.assertEqual(self.client.get(thumb, HTTP_IF_NONE_MATCH=small["ETag"]).status_code, 304)
        self.client.force_login(self.owner.user)
        self.choose("upload", photo=SimpleUploadedFile("bad.png", b"bad", "image/png"))
        self.assertEqual(bytes(UploadedAvatar.objects.get().image), result.content)
        self.choose("initials")
        self.assertEqual(self.client.get(self.uploaded).status_code, 200)
        self.client.force_login(self.viewer.user)
        self.assertEqual(self.client.get(self.uploaded).status_code, 404)
        self.assertEqual(self.client.get(thumb, HTTP_IF_NONE_MATCH=small["ETag"]).status_code, 404)
        self.client.force_login(self.owner.user)
        self.choose("upload")
        self.assertContains(self.client.get(self.public), self.uploaded)

    @patch("club.avatars.download")
    def test_remote_thumbnail_is_shared_by_header_and_map_and_generated_once(self, download):
        image = BytesIO()
        Image.new("RGB", (200, 150), "orange").save(image, "PNG")
        download.return_value = image.getvalue()
        self.link("github")
        page = self.client.get(reverse("home"))
        thumb = page.context["sky"]["people"][0]["avatar"]
        self.assertTrue(thumb)
        self.assertContains(page, f'class="account-photo" src="{thumb}"')
        self.client.force_login(self.viewer.user)
        self.assertEqual(self.client.get(reverse("star_page"), {"region": region(self.profile)}).json()["people"][0]["avatar"], "")
        self.profile.map_photo = True
        self.profile.save(update_fields=["map_photo"])
        page = self.client.get(reverse("star_page"), {"region": region(self.profile)}).json()
        self.assertEqual(page["people"][0]["avatar"], thumb)
        download.assert_not_called()
        self.assertEqual(self.client.get(thumb).status_code, 200)
        self.client.force_login(self.viewer.user)
        self.assertEqual(self.client.get(thumb).status_code, 200)
        download.assert_called_once()

    def test_replacing_upload_updates_own_map_thumbnail_without_public_map_opt_in(self):
        thumbnails = []
        images = []
        for color in ["red", "blue"]:
            buffer = BytesIO()
            Image.new("RGB", (80, 80), color).save(buffer, "PNG")
            self.choose("upload", photo=SimpleUploadedFile("photo.png", buffer.getvalue(), "image/png"))
            page = self.client.get(reverse("home"))
            thumb = page.context["sky"]["people"][0]["avatar"]
            self.assertContains(page, f'class="account-photo" src="{thumb}"')
            response = self.client.get(thumb)
            self.assertEqual(response.status_code, 200)
            thumbnails.append(thumb)
            images.append(response.content)
        self.assertNotEqual(*thumbnails)
        self.assertNotEqual(*images)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.map_photo)
