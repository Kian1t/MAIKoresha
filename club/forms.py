import re
from urllib.parse import urlsplit

from django import forms

from .models import Contribution, Profile, Project, Skill
from .groups import parse_group
from .thumbnails import MAX_BYTES, webp
from projects.covers import repository_url


class ProfileForm(forms.ModelForm):
    link_fields = {"github": "github_url", "hh": "hh_url", "telegram": "telegram_username"}

    def __init__(self, *args, member=None, import_source=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["study_group"].required = True
        self.fields["study_group"].error_messages["required"] = "Укажите группу МАИ."
        skills = self.fields["skills"]
        skills.required = False
        skills.queryset = skills.queryset.order_by("category", "name")
        if member is None:
            return
        self.fields.pop("is_graduate")
        if not self.instance.is_graduate:
            self.fields.pop("graduation_year")
        accounts = self.linked_accounts = {item.provider: item for item in member.linked_accounts.all()}
        for provider, field_name in self.link_fields.items():
            if provider in accounts:
                self.fields.pop(field_name, None)
            else:
                self.fields[field_name].widget.attrs["form"] = "editor-form"
        if self.is_bound:
            return
        # A new profile gets the available defaults. An existing profile imports only the chosen source.
        sources = [import_source] if import_source else []
        if import_source == "all" or (not self.instance.pk and not import_source):
            sources = ["hh", "telegram", "github"]
        imported = {}
        for source in sources:
            if source not in accounts:
                continue
            details = accounts[source].details
            for field, key in (("name", "name"), ("desired_role", "role")):
                if details.get(key):
                    imported.setdefault(field, details[key])
            if details.get("skills"):
                names = {name.casefold() for name in details["skills"]}
                matched = {s.pk for s in Skill.objects.all() if s.name.casefold() in names}
                if self.instance.pk:
                    matched.update(self.instance.skills.values_list("pk", flat=True))
                imported.setdefault("skills", set()).update(matched)
        self.initial.update(imported)

    telegram_username = forms.CharField(
        label="Telegram", max_length=100, required=False,
        widget=forms.TextInput(attrs={"placeholder": "@username или https://t.me/username"}),
    )

    class Meta:
        model = Profile
        fields = ["name", "study_group", "is_graduate", "graduation_year", "map_photo",
                  "desired_role", "opportunity", "skills", "github_url", "hh_url", "telegram_username"]
        help_texts = {"study_group": "Курс определяется по коду группы.",
                      "graduation_year": "Для выпускников. Можно оставить пустым."}
        labels = {"study_group": "Группа МАИ", "map_photo": "Показывать моё фото другим на карте при приближении"}
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Имя и фамилия"}),
            "study_group": forms.TextInput(attrs={"placeholder": "М8О-103БВ-26", "spellcheck": "false"}),
            "skills": forms.CheckboxSelectMultiple(),
            "github_url": forms.URLInput(attrs={"placeholder": "https://github.com/username"}),
            "hh_url": forms.URLInput(attrs={"placeholder": "https://hh.ru/resume/…"}),
        }

    def clean_study_group(self):
        value = self.cleaned_data["study_group"]
        info = parse_group(value)
        if info:
            return info.code
        if self.instance.pk and value == self.instance.study_group:
            return value
        raise forms.ValidationError("Введите полное обозначение из личного кабинета МАИ, например М8О-103БВ-26.")

    def clean_github_url(self):
        value = self.cleaned_data["github_url"]
        if value:
            url = urlsplit(value)
            if url.scheme != "https" or url.netloc.lower() != "github.com" or not url.path.strip("/"):
                raise forms.ValidationError("Укажите HTTPS-ссылку на профиль GitHub.")
        return value

    def clean_hh_url(self):
        value = self.cleaned_data["hh_url"]
        if not value:
            return ""
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc.lower() != "hh.ru" or not re.fullmatch(r"/resume/[a-zA-Z0-9]{1,100}/?", url.path):
            raise forms.ValidationError("Укажите ссылку на своё резюме вида https://hh.ru/resume/…")
        return "https://hh.ru" + url.path.rstrip("/")

    def clean_telegram_username(self):
        value = self.cleaned_data["telegram_username"]
        if value.startswith("https://t.me/"):
            value = value.removeprefix("https://t.me/").removesuffix("/")
        else:
            value = value.removeprefix("@")
        if value and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", value):
            raise forms.ValidationError("Введите имя Telegram из 5–32 латинских букв, цифр и подчёркиваний.")
        return value


class ProfileCompletionForm(ProfileForm):
    """The minimum public identity, using the same group validation as settings."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields = {key: self.fields[key] for key in ("name", "study_group")}


class ProjectForm(forms.ModelForm):
    cover_file = forms.FileField(label="Своя обложка", required=False,
        help_text="До 5 МБ. Загруженная обложка заменит превью репозитория.",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}))
    remove_cover = forms.BooleanField(label="Убрать свою обложку и использовать превью репозитория", required=False)
    contribution = forms.CharField(
        label="Мой вклад", max_length=Contribution._meta.get_field("text").max_length,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Какую часть работы сделали лично вы?"}),
    )

    class Meta:
        model = Project
        fields = ["title", "description", "technologies", "contribution", "result_url", "repository_url", "cover_file", "remove_cover"]
        help_texts = {"repository_url": "GitHub или GitLab.com. Если в публичном репозитории есть обложка или скриншот, клуб сможет использовать их для карточки."}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Что делает проект и для кого?"}),
            "technologies": forms.CheckboxSelectMultiple(),
            "result_url": forms.URLInput(attrs={"placeholder": "https://…"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["technologies"].queryset = Skill.objects.order_by("category", "name")
        if not self.instance.pk or not hasattr(self.instance, "cover"):
            self.fields.pop("remove_cover")

    def clean_repository_url(self):
        value = self.cleaned_data["repository_url"]
        if self.is_bound and "repository_url" not in self.data:
            return self.instance.repository_url
        if value and not repository_url(value):
            raise forms.ValidationError("Укажите ссылку на репозиторий GitHub или GitLab.com.")
        return repository_url(value)

    def clean_cover_file(self):
        upload = self.cleaned_data.get("cover_file")
        if upload:
            if upload.size > MAX_BYTES:
                raise forms.ValidationError("Выберите обложку размером до 5 МБ.")
            return webp(upload, (640, 320))
        return None

    def clean_result_url(self):
        value = self.cleaned_data["result_url"]
        if value and urlsplit(value).scheme not in {"https", "http"}:
            raise forms.ValidationError("Укажите ссылку, начинающуюся с https:// или http://.")
        return value
