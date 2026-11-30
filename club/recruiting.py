import unicodedata

from django import forms
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import Profile, Skill, SkillSuggestion, WorkExperience
from .search import search_context
from .views import member_only


def skill_key(name):
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


@member_only
def find_people(request, member):
    return render(request, "find.html", search_context(request.GET))


@member_only
def map_results(request, member):
    return render(request, "map_results.html", search_context(request.GET))


class JobForm(forms.ModelForm):
    class Meta:
        model = WorkExperience
        fields = ["role", "organization", "start", "end", "description"]
        widgets = {
            "start": forms.DateInput(format="%Y-%m", attrs={"type": "month"}),
            "end": forms.DateInput(format="%Y-%m", attrs={"type": "month"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ("start", "end"):
            self.fields[field].input_formats = ["%Y-%m"]

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        today = timezone.localdate()
        if start and start > today:
            self.add_error("start", "Начало работы не может быть в будущем.")
        if end and (end > today or (start and end < start)):
            self.add_error("end", "Укажите месяц от начала работы до текущего месяца.")
        return data


@member_only
@require_http_methods(["GET", "POST"])
def edit_job(request, member, pk=None):
    profile = Profile.objects.filter(member=member).first()
    if not profile:
        messages.info(request, "Сначала заполните профиль, затем откроется форма опыта работы.")
        return redirect(reverse("edit_profile") + "?section=experience")
    job = get_object_or_404(WorkExperience, pk=pk, profile=profile) if pk else WorkExperience(profile=profile)
    form = JobForm(request.POST if request.method == "POST" else None, instance=job)
    in_settings = request.GET.get("section") == "settings"
    return_url = (reverse("edit_profile", query={"section": "settings"}, fragment="experience")
                  if in_settings else reverse("person", args=[profile.pk]))
    if request.method == "POST":
        if pk and request.POST.get("action") == "delete":
            job.delete()
            return redirect(return_url)
        if form.is_valid():
            form.save()
            return redirect(return_url)
    return render(request, "edit.html", {
        "form": form, "title": "Редактировать опыт" if pk else "Добавить опыт",
        "intro": "Можно добавить стажировку или работу в команде. Если вы ещё здесь работаете, оставьте месяц окончания пустым.",
        "cancel_url": return_url, "deletable": bool(pk),
        "account_tab": "profile" if in_settings else None, "profile": profile,
    })


class SuggestForm(forms.Form):
    name = forms.CharField(label="Название навыка", max_length=48)
    category = forms.ChoiceField(label="Направление")
    reason = forms.CharField(label="Где применяется", max_length=240, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        categories = set(Skill.objects.values_list("category", flat=True)) | {"Другие навыки"}
        self.fields["category"].choices = [(name, name) for name in sorted(categories)]


@member_only
@require_http_methods(["GET", "POST"])
def suggest_skill(request, member):
    form = SuggestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        key = skill_key(data["name"])
        with transaction.atomic():
            if any(skill_key(name) == key for name in Skill.objects.values_list("name", flat=True)):
                form.add_error("name", "Такой навык уже есть в справочнике.")
            else:
                _, created = SkillSuggestion.objects.get_or_create(key=key, defaults={**data, "member": member})
                if created:
                    messages.success(request, "Предложение отправлено администратору.")
                    return redirect("suggest_skill")
                form.add_error("name", "Такой навык уже предлагали.")
    return render(request, "suggest.html", {"form": form, "suggestions": SkillSuggestion.objects.filter(member=member).order_by("-pk")})
