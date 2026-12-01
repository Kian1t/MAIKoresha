import json
import re
from html.parser import HTMLParser
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import normpath
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from club.models import CachedThumbnail
from club.thumbnails import cached_thumbnail, digest, download, webp


def repository_url(value):
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    path = parsed.path.strip("/").removesuffix(".git")
    parts = path.split("/")
    if (parsed.scheme not in ("https", "http") or parsed.netloc.lower() not in ("github.com", "gitlab.com")
            or len(parts) < 2 or (parsed.hostname == "github.com" and len(parts) != 2)
            or not all(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) and part not in (".", "..", "-") for part in parts)):
        return ""
    return f"https://{parsed.hostname}/{path}"


class SocialImage(HTMLParser):
    url = ""

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            fields = dict(attrs)
            if fields.get("property") == "og:image":
                self.url = fields.get("content") or ""


def cover_version(repository):
    if urlsplit(repository).hostname == "github.com":
        return digest("github-preview-v3:" + repository)
    return digest(repository)


SCREEN = re.compile(r"\b(?:screen[ -]?shots?|previews?|covers?|demos?|демо|скриншот\w*|обложк\w*)\b", re.I)
HEADING = re.compile(r"\b(?:screen[ -]?shots?|previews?|demos?|демо\w*|скриншот\w*)\b", re.I)
DECORATION = re.compile(r"\b(?:badges?|avatars?|icons?|logos?|favicon|shields?|бейдж\w*|аватар\w*|иконк\w*|логотип\w*)\b", re.I)
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
RAW_HOST = "raw.githubusercontent.com"
ATTACHMENT_HOST = "github.com"
SOCIAL_HOST = "repository-images.githubusercontent.com"
README_IMAGE_HOSTS = {"user-images.githubusercontent.com", "camo.githubusercontent.com"}
ATTACHMENT_CDN = "github-production-user-asset-6210df.s3.amazonaws.com"


def image_words(value):
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", unquote(value))
    return re.sub(r"[_./-]|(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", words)


class ReadmeImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
        self.level = None
        self.heading = []
        self.section = None

    def handle_starttag(self, tag, attrs):
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.level = int(tag[1])
            self.heading = []
        if tag == "img" and self.section is not None:
            attrs = dict(attrs)
            source = attrs.get("src") or ""
            label = attrs.get("alt") or ""
            if source and not DECORATION.search(image_words(label)):
                self.images.append(source)

    def handle_data(self, data):
        if self.level is not None:
            self.heading.append(data)

    def handle_endtag(self, tag):
        if self.level is not None and tag == f"h{self.level}":
            if HEADING.search(" ".join(self.heading)):
                self.section = self.level
            elif self.section is not None and self.level <= self.section:
                self.section = None
            self.level = None


def tree_image_rank(path):
    parts = PurePosixPath(path).parts
    if not parts or any(part.startswith(".") for part in parts) or DECORATION.search(image_words(path)):
        return None
    if PurePosixPath(path).suffix.lower() not in EXTENSIONS:
        return None
    if SCREEN.search(image_words(parts[-1])):
        return 0
    if any(part.casefold() in {"screenshots", "screenshot", "previews"} for part in parts[:-1]):
        return 1
    return None


class GitHubCover:
    def __init__(self, repository):
        self.repository = repository
        self.path = urlsplit(repository).path.strip("/")
        self.api = "https://api.github.com/repos/" + self.path
        self.deadline = monotonic() + 10
        self.seen = set()
        self.attempts = 0

    def get(self, url, host, *, redirects=(), **kwargs):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("GitHub cover import timed out")
        return download(url, [host, *redirects], timeout=min(remaining, 3), **kwargs)

    def metadata(self, path, **kwargs):
        try:
            return self.get(self.api + path, "api.github.com", **kwargs)
        except HTTPError as error:
            if error.code not in (404, 409, 410):
                raise
            return b""

    def json_metadata(self, path):
        data = json.loads(self.metadata(path) or "{}")
        return data if isinstance(data, dict) else {}

    def thumbnail(self, url, host, *, custom=False):
        if url in self.seen or self.attempts >= 8:
            return b""
        self.seen.add(url)
        self.attempts += 1
        try:
            redirects = (ATTACHMENT_CDN,) if host == ATTACHMENT_HOST else ()
            data = self.get(url, host, redirects=redirects)
            return webp(BytesIO(data), (640, 320), min_size=None if custom else (240, 130))
        except HTTPError as error:
            if error.code not in (404, 410):
                raise
        except (ValidationError, ValueError):
            pass
        return b""

    def raw(self, path):
        return f"https://{RAW_HOST}/{self.path}/HEAD/{quote(path, safe='/')}"

    def readme_urls(self):
        rendered = self.metadata("/readme", accept="application/vnd.github.html+json")
        parser = ReadmeImages()
        parser.feed(rendered.decode("utf-8", "replace"))
        local, attachments = [], []
        folder = None
        for source in parser.images:
            try:
                url = urlsplit(source)
            except ValueError:
                continue
            path = unquote(url.path)
            if DECORATION.search(image_words(path)):
                continue
            if url.hostname == ATTACHMENT_HOST and path.startswith("/user-attachments/assets/"):
                attachments.append((source, ATTACHMENT_HOST))
            elif url.hostname in README_IMAGE_HOSTS:
                attachments.append((source, url.hostname))
            elif url.hostname == RAW_HOST and path.casefold().startswith(f"/{self.path.casefold()}/"):
                local.append((source, RAW_HOST))
            elif url.hostname == "github.com" and path.casefold().startswith(f"/{self.path.casefold()}/"):
                ref_path = path[len(self.path) + 2:]
                if ref_path.startswith(("blob/", "raw/")):
                    local.append((f"https://{RAW_HOST}/{self.path}/{quote(ref_path.split('/', 1)[1], safe='/')}", RAW_HOST))
            elif not url.scheme and not url.netloc and PurePosixPath(path).suffix.lower() in EXTENSIONS:
                if folder is None:
                    metadata = self.json_metadata("/readme")
                    folder = PurePosixPath(metadata.get("path") or "README.md").parent
                relative = str(folder / path) if not path.startswith("/") else path.lstrip("/")
                relative = normpath(relative)
                if relative != ".." and not relative.startswith("../"):
                    local.append((self.raw(relative), RAW_HOST))
        return local + attachments

    def load(self):
        social = SocialImage()
        social.feed(self.get(self.repository, "github.com", head_only=True).decode("utf-8", "replace"))
        if urlsplit(social.url).hostname == SOCIAL_HOST:
            image = self.thumbnail(social.url, SOCIAL_HOST, custom=True)
            if image:
                return image
        for url, host in self.readme_urls():
            image = self.thumbnail(url, host)
            if image:
                return image
        tree = self.json_metadata("/git/trees/HEAD?recursive=1")
        candidates = []
        for item in tree.get("tree", []):
            if item.get("type") == "blob" and item.get("mode") in {"100644", "100755"}:
                path = item["path"]
                rank = tree_image_rank(path)
                if rank is not None:
                    candidates.append((rank, path))
        for _, path in sorted(candidates, key=lambda item: (item[0], item[1].casefold(), item[1])):
            image = self.thumbnail(self.raw(path), RAW_HOST)
            if image:
                return image
        return b""


def repository_thumbnail(repository, *, refresh=False, existing_only=False):
    def load():
        if urlsplit(repository).hostname == "github.com":
            return GitHubCover(repository).load()
        path = quote(urlsplit(repository).path.strip("/"), safe="")
        project = json.loads(download(f"https://gitlab.com/api/v4/projects/{path}", ["gitlab.com"]))
        if not isinstance(project, dict) or project.get("visibility") != "public" or not project.get("avatar_url"):
            return b""
        return webp(BytesIO(download(project["avatar_url"], ["gitlab.com", "gitlab-static.net"])), (640, 320))

    return cached_thumbnail(cover_version(repository), load, refresh=refresh, existing_only=existing_only,
                            report_pending=existing_only)


def request_repository_cover(repository, *, refresh=False):
    """Make the next authorized image request eligible to import this preview."""
    key = cover_version(repository)
    now = timezone.now()
    if refresh:
        CachedThumbnail.objects.update_or_create(pk=key, defaults={"retry_at": now})
    else:
        CachedThumbnail.objects.only("pk").get_or_create(pk=key, defaults={"retry_at": now})


def available_repository_covers():
    # A due row is shown on the page so its lazy image request can start the import.
    # Permanent misses and transient failures still inside their retry window stay hidden.
    return CachedThumbnail.objects.filter(~Q(image=b"") | Q(loading=True) | Q(retry_at__lte=timezone.now()))


def attach_cached_covers(projects):
    automatic = [project for project in projects if not hasattr(project, "cover") and project.repository]
    keys = {cover_version(project.repository) for project in automatic}
    available = set(available_repository_covers().filter(pk__in=keys).values_list("pk", flat=True))
    for project in automatic:
        key = cover_version(project.repository)
        project.has_cached_cover = key in available
