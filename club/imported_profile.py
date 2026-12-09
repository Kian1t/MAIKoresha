"""Group imported profile values by field, retaining their sources."""
from collections import defaultdict


FIELD_LABELS = {
    "name": "Имя в сервисе", "first_name": "Имя", "last_name": "Фамилия",
    "city": "Город", "company": "Организация", "bio": "О себе",
    "repos": "Публичные репозитории", "photo": "Фотографии",
}


def aggregate_fields(accounts):
    fields = defaultdict(dict)
    for account in accounts:
        for key, value in account.details.items():
            if key not in FIELD_LABELS or value is None:
                continue
            label = str(value).strip()
            if not label:
                continue
            match = label if key == "photo" else " ".join(label.casefold().split())
            entry = fields[key].setdefault(match, {"label": label, "sources": []})
            source = account.get_provider_display()
            if source not in entry["sources"]:
                entry["sources"].append(source)
    return [{"key": key, "label": label, "values": list(fields[key].values())}
            for key, label in FIELD_LABELS.items() if key in fields]
