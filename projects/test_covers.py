from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from club.models import Membership, Profile, Project


class CoverTests(TestCase):
    def setUp(self):
        member = Membership.objects.create(user=get_user_model().objects.create_user("author"), is_active=True)
        self.author = Profile.objects.create(member=member, name="Автор")
        self.client.force_login(member.user)
        output = BytesIO()
        Image.new("RGB", (400, 200), "blue").save(output, "PNG")
        self.png = output.getvalue()
        self.fields = {"title": "Проект", "description": "Описание", "contribution": "Вклад",
                       "repository_url": "https://github.com/example/project"}

    @patch("projects.covers.download")
    def test_fetch_on_save_cache_across_projects_and_manual_override(self, fetch):
        fetch.side_effect = [b'<meta property="og:image" content="https://repository-images.githubusercontent.com/1/banner">',
                             self.png]
        self.client.post(reverse("projects:new"), self.fields)
        project = Project.objects.get()
        repo_cover = project.cover_url
        result = self.client.get(repo_cover)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(Image.open(BytesIO(result.content)).size, (640, 320))
        self.assertContains(self.client.get(reverse("projects:index")), repo_cover)
        self.client.post(reverse("projects:new"), self.fields)
        form = {**self.fields, "cover_file": SimpleUploadedFile("cover.png", self.png)}
        edit = reverse("projects:edit", args=[project.pk])
        self.client.post(edit, form)
        manual_cover = Project.objects.get(pk=project.pk).cover_url
        self.assertNotEqual(manual_cover, repo_cover)
        self.assertEqual(self.client.get(manual_cover).status_code, 200)
        self.assertEqual(self.client.get(repo_cover).status_code, 404)
        self.client.post(edit, {**self.fields, "remove_cover": "on"})
        self.assertEqual(Project.objects.get(pk=project.pk).cover_url, repo_cover)
        self.assertEqual(self.client.get(repo_cover).status_code, 200)
        self.assertEqual(fetch.call_count, 2)

    @patch("projects.covers.download")
    def test_private_or_unknown_image_host_uses_placeholder_and_remembers_miss(self, fetch):
        for index, result in enumerate([HTTPError("", 404, "private", {}, None),
                                       b'<meta property="og:image" content="https://example.net/default">']):
            fetch.side_effect = [result]
            project = Project.objects.create(owner=self.author, title="Архив", result_url=f"https://github.com/team/r{index}")
            self.assertEqual(self.client.get(project.cover_url).status_code, 404)
            self.assertEqual(self.client.get(project.cover_url).status_code, 404)
            self.assertEqual(fetch.call_count, index + 1)

    @patch("projects.covers.download")
    def test_generated_github_preview_replaces_cached_miss(self, fetch):
        from club.models import CachedThumbnail
        from club.thumbnails import digest

        project = Project.objects.create(owner=self.author, title="Red Wings", repository_url=self.fields["repository_url"])
        CachedThumbnail.objects.create(key=digest(project.repository), image=b"")
        fetch.side_effect = [b'<meta property="og:image" content="https://opengraph.githubassets.com/hash/example/project">', self.png]
        for _ in range(2):
            response = self.client.get(project.cover_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Image.open(BytesIO(response.content)).format, "WEBP")
        self.assertEqual(fetch.call_count, 2)

    @patch("projects.covers.download")
    def test_gitlab_subgroup_uses_public_project_photo(self, fetch):
        fetch.side_effect = [b'{"visibility":"public","avatar_url":"https://gitlab.com/uploads/project/avatar/1/a.png"}',
                             self.png]
        project = Project.objects.create(owner=self.author, title="Макет", repository_url="https://gitlab.com/team/lab/map.git")
        self.assertEqual(self.client.get(project.cover_url).status_code, 200)
        self.assertEqual(fetch.call_args_list[0].args[0], "https://gitlab.com/api/v4/projects/team%2Flab%2Fmap")
