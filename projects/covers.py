import json
import re
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import quote, urlsplit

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


def repository_thumbnail(repository):
    def load():
        if urlsplit(repository).hostname == "github.com":
            parser = SocialImage()
            parser.feed(download(repository, ["github.com"], head_only=True).decode("utf-8", "replace"))
            url = parser.url
            # GitHub's generated card also contains the owner's avatar. Only use custom artwork.
            if urlsplit(url).hostname != "repository-images.githubusercontent.com":
                return b""
            domains = ["repository-images.githubusercontent.com"]
        else:
            path = quote(urlsplit(repository).path.strip("/"), safe="")
            project = json.loads(download(f"https://gitlab.com/api/v4/projects/{path}", ["gitlab.com"]))
            if not isinstance(project, dict):
                return b""
            url = project.get("avatar_url")
            if project.get("visibility") != "public" or not url:
                return b""
            domains = ["gitlab.com", "gitlab-static.net"]
        return webp(BytesIO(download(url, domains)), (640, 320))

    return cached_thumbnail(digest(repository), load)
