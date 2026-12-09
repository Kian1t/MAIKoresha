from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .galaxies import region
from .models import CachedThumbnail, Membership, Profile, UploadedAvatar
from .thumbnails import digest


class AvatarTests(TestCase):
    def setUp(self):
        self.owner = Membership.objects.create(user=get_user_model().objects.create_user("owner"), is_active=True)
        self.viewer = Membership.objects.create(user=get_user_model().objects.create_user("viewer"), is_active=True)
        self.profile = Profile.objects.create(member=self.owner, name="Участник", study_group="М8О-101Б-26")
        self.client.force_login(self.owner.user)
        self.public = reverse("person", args=[self.profile.pk])
        self.uploaded = reverse("uploaded_avatar", args=[self.owner.pk])

    def link(self, provider):
        return self.owner.linked_accounts.create(provider=provider, external_id="123",
            url="https://example.org/profile", details={"photo": f"https://example.org/{provider}.jpg"})

    def choose(self, source, **fields):
        response = self.client.post(reverse("set_avatar"), {"avatar_source": source, **fields})
        self.assertRedirects(response, reverse("edit_profile") + "?section=settings#avatar", fetch_redirect_response=False)
        self.owner.refresh_from_db()

    def test_auto_manual_and_missing_photos(self):
        def assert_chosen(account):
            owner = Membership.objects.get(pk=self.owner.pk)
            self.assertEqual(owner.avatar_url, account.photo if account else "")
            page = self.client.get(self.public)
            if account:
                self.assertContains(page, f'class="member-photo" src="{owner.profile_photo_url}"')
                self.assertNotContains(page, account.photo)
            else:
                self.assertNotContains(page, 'class="member-photo"')

        assert_chosen(None)
        git = self.link("github")
        tg = self.link("telegram")
        self.choose("hh")
        self.assertEqual(self.owner.avatar_source, "auto")
        assert_chosen(git)
        thumb = Membership.objects.get(pk=self.owner.pk).thumbnail_url
        for route in [reverse("home"), reverse("directory")]:
            self.assertContains(self.client.get(route), thumb)
        self.choose("telegram")
        assert_chosen(tg)
        tg.details["photo"] = "https://example.org/new.jpg"
        tg.save()
        assert_chosen(tg)
        self.client.post(reverse("telegram_disconnect"))
        assert_chosen(None)
        self.choose("telegram")
        self.assertEqual(self.owner.avatar_source, "initials")
        self.choose("auto")
        assert_chosen(git)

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
    def test_concurrent_thumbnail_can_revalidate_after_first_fill(self, download):
        image = BytesIO()
        Image.new("RGB", (128, 128), "orange").save(image, "JPEG")
        self.link("github")
        url = Membership.objects.get(pk=self.owner.pk).thumbnail_url
        reader = self.client_class()
        reader.force_login(self.viewer.user)

        def finish_download(*args):
            waiting = reader.head(url)
            self.assertEqual(waiting.status_code, 503)
            self.assertIn("no-store", waiting["Cache-Control"])
            self.assertIn("Retry-After", waiting)
            return image.getvalue()

        download.side_effect = finish_download
        first = self.client.get(url)
        self.assertEqual(reader.head(url).status_code, 200)
        self.assertEqual(reader.get(url).content, first.content)
        download.assert_called_once()

    @patch("club.avatars.download")
    def test_select_provider_defers_download_until_image_request(self, download):
        image = BytesIO()
        Image.new("RGB", (128, 128), "red").save(image, "JPEG")
        download.return_value = image.getvalue()
        self.link("github")
        self.choose("github")
        thumbnail = Membership.objects.get(pk=self.owner.pk).thumbnail_url
        self.assertContains(self.client.get(self.public), "member-photo")
        download.assert_not_called()
        self.assertEqual(self.client.get(thumbnail).status_code, 200)
        self.assertEqual(self.client.get(thumbnail).status_code, 200)
        download.assert_called_once()

    @patch("club.thumbnails.build_opener")
    def test_selected_telegram_avatar_recovers_from_old_negative_cache(self, opener):
        account = self.link("telegram")
        account.details = {"photo": "https://cdn4.telesco.pe/file/avatar.jpg"}
        account.save()
        self.choose("telegram")
        version = self.owner.thumbnail_key
        image = BytesIO()
        Image.new("RGB", (192, 192), "green").save(image, "JPEG")
        opener.return_value.open.side_effect = lambda *args, **kwargs: BytesIO(image.getvalue())

        for size, url, key in [(64, self.owner.thumbnail_url, version),
                               (512, self.owner.profile_photo_url, digest(f"avatar:512:{version}"))]:
            with self.subTest(size=size):
                CachedThumbnail.objects.create(key=key, image=b"", retry_at=None)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                with Image.open(BytesIO(response.content)) as result:
                    self.assertEqual((result.format, result.size), ("WEBP", (size, size)))
                self.assertEqual(self.client.get(url).content, response.content)
        requests = opener.return_value.open.call_args_list
        self.assertEqual([call.args[0].full_url for call in requests], [account.photo] * 2)

    @patch("club.thumbnails.build_opener")
    def test_unavailable_avatar_is_not_downloaded_on_every_request(self, opener):
        account = self.link("telegram")
        account.details = {"photo": "https://cdn4.telesco.pe/file/missing.jpg"}
        account.save()
        self.choose("telegram")
        opener.return_value.open.return_value = BytesIO(b"")
        for _ in range(2):
            self.assertEqual(self.client.get(self.owner.thumbnail_url).status_code, 404)
        opener.return_value.open.assert_called_once()
        self.assertIsNotNone(CachedThumbnail.objects.get(pk=self.owner.thumbnail_key).retry_at)

    @patch("club.avatars.download")
    def test_profile_photo_hides_external_source_and_rechecks_access_to_cached_image(self, download):
        image = BytesIO()
        Image.new("RGB", (640, 512), "blue").save(image, "JPEG")
        download.return_value = image.getvalue()
        account = self.link("telegram")
        self.client.force_login(self.viewer.user)
        page = self.client.get(self.public)
        photo = Membership.objects.get(pk=self.owner.pk).profile_photo_url
        self.assertContains(page, f'class="member-photo" src="{photo}"')
        self.assertNotContains(page, account.url)
        self.assertNotContains(page, account.photo)
        response = self.client.get(photo)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(Image.open(BytesIO(response.content)).size, (512, 512))
        conditional = {"HTTP_IF_NONE_MATCH": response["ETag"]}
        self.assertEqual(self.client.get(photo, **conditional).status_code, 304)
        download.assert_called_once()
        self.viewer.is_active = False
        self.viewer.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(photo, **conditional).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(photo, **conditional), reverse("login") + "?next=" + photo)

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
        Profile.objects.create(member=self.viewer, name="Читатель", study_group="М8О-102БВ-26")
        self.client.force_login(self.viewer.user)
        self.assertEqual(self.client.get(reverse("star_page"), {"region": region(self.profile)}).json()["people"][0]["avatar"], "")
        query = {"q": self.profile.name}
        for route in ("map_results", "home"):
            result = self.client.get(reverse(route), query, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertContains(result, self.profile.name)
            self.assertNotContains(result, thumb)
        self.assertContains(self.client.get(reverse("directory"), query), thumb)
        self.profile.map_photo = True
        self.profile.save(update_fields=["map_photo"])
        page = self.client.get(reverse("star_page"), {"region": region(self.profile)}).json()
        self.assertEqual(page["people"][0]["avatar"], thumb)
        self.assertContains(self.client.get(reverse("map_results"), query), thumb)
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
