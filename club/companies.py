"""Versioned company names and local image assets shared by profiles and search."""
import hashlib
import json
import unicodedata
from functools import cache
from pathlib import Path


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


class CompanyDirectory:
    def __init__(self, path):
        entries = json.loads(path.read_text(encoding="utf-8"))
        self.by_id = {entry["id"]: entry for entry in entries}
        self.aliases = {}
        for entry in entries:
            for name in [entry["name"], *entry["aliases"]]:
                self.aliases.setdefault(normalized(name), set()).add(entry["id"])

    def key(self, name):
        name = normalized(name)
        matches = self.aliases.get(name, ())
        if len(matches) == 1:
            return next(iter(matches))
        return "manual:" + hashlib.sha256(name.encode()).hexdigest()

    def matching(self, query):
        needle = normalized(query)
        return {key for alias, keys in self.aliases.items() if needle in alias for key in keys}


@cache
def directory():
    return CompanyDirectory(Path(__file__).with_name("data") / "companies-v1.json")
