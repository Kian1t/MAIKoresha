import re
from dataclasses import dataclass
from functools import lru_cache


LOOKALIKES = str.maketrans("ABCEHKMOPTX", "АВСЕНКМОРТХ")
DASHES = str.maketrans({char: "-" for char in "‐‑‒–—−"})
CODE = re.compile(r"([А-ЯЁ]+)([1-9][0-9]?)([А-ЯЁ]+)-([1-6])([0-9]{2})([А-ЯЁ]+)-([0-9]{2})")
PROGRAMS = {"БВ": "Базовое высшее образование", "СВ": "Специализированное высшее образование",
            "Б": "Бакалавриат", "М": "Магистратура", "С": "Специалитет / базовое высшее образование"}


@dataclass(frozen=True)
class StudyGroup:
    code: str
    institute: int
    course: int
    number: str
    program: str
    admission_year: int

    @property
    def map_label(self):
        return f"{self.course}{self.number}"

    @property
    def education(self):
        return PROGRAMS.get(self.program, self.program)


@lru_cache(maxsize=1024)
def parse_group(value):
    code = "".join(value.upper().translate(DASHES).translate(LOOKALIKES).split())
    match = CODE.fullmatch(code)
    if not match:
        return None
    _, institute, _, course, number, program, year = match.groups()
    yy = int(year)
    return StudyGroup(code, int(institute), int(course), number, program, (1900 if yy >= 70 else 2000) + yy)


def legacy_map_label(value):
    # A partial group number can still label an old territory. A course alone cannot.
    match = re.search(r"(?:^|[-\s])([1-6][0-9]{2})(?:\D|$)", value)
    return match.group(1) if match else ""


def study_course(group, year):
    info = parse_group(group)
    if info:
        return info.course
    if year:
        return year
    match = re.search(r"\b([1-6])(?:-й)?\s*курс\b|\bкурс\s*([1-6])\b", group, re.I)
    return int(match.group(1) or match.group(2)) if match else None


def cohort(group, course, graduate, year):
    if graduate:
        return f"alumni:{year or ''}"
    number = study_course(group, course)
    # Legacy profiles sometimes contain just a course in the group field.
    label = "" if not group or ("курс" in group.casefold() and not legacy_map_label(group)) else group
    return f"{number or 'unknown'}:{label}"
