from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.vary import vary_on_headers

from .forms import ProfileForm, ProjectForm
from .groups import legacy_map_label, study_course
from .imported_profile import aggregate_fields
from .models import Contribution, LinkedAccount, Membership, Profile, Project
from .providers import configured
from .search import published_profiles, search_context
from projects.forms import OpeningFormSet
from projects.recruitment import attach_project_cards, recruitment_feed


def member_only(view):
    @never_cache
    @login_required
    @wraps(view)
    def guarded(request, *args, **kwargs):
        member = Membership.objects.filter(user=request.user, is_active=True).first()
        if member is None:
            return render(request, "entrance.html", {"denied": True}, status=403)
        return view(request, member, *args, **kwargs)
    return guarded


def people_view_context(request, member, view, open_search=False):
    context = search_context(request.GET)
    filters = request.GET.copy()
    filters.pop("search", None)
    opened = filters.copy()
    opened["search"] = "1"
    search_open = request.GET.get("search") != "0" and (open_search or context["filtered"] or "search" in request.GET)
    if context["filtered"]:
        filters["search"] = "0"
    context.update(
        member=member, people_view=view, people_path=reverse(view), search_open=search_open,
        open_search_url=reverse(view, query=opened), close_search_url=reverse(view, query=filters),
        people_query=(opened if search_open else filters).urlencode(),
    )
    return context


@member_only
@vary_on_headers("X-Requested-With")
def home(request, member):
    people = []
    context = people_view_context(request, member, "home")
    profiles = [row["person"] for row in context["matches"]]
    if not any(profile.member_id == member.pk for profile in profiles):
        own = published_profiles().filter(member=member).first()
        if own:
            profiles.append(own)
    projects = attach_project_cards(profiles, member)
    for profile in profiles:
        people.append({
            "name": profile.name, "group": " ".join(profile.study_group.split()),
            "group_label": profile.group_info.map_label if profile.group_info else legacy_map_label(profile.study_group),
            "year": study_course(profile.study_group, profile.study_year), "self": profile.member_id == member.pk,
            "projects": [p.pk for p in profile.preview_projects],
            "skills": [skill.name for skill in profile.skills.all()],
            "url": reverse("person", args=[profile.pk]),
        })
    if not any(person["self"] for person in people):
        people.append({"name": "Мой профиль", "group": "", "year": None, "skills": [], "self": True, "url": reverse("edit_profile")})
    context.update(people=people, project_cards=projects)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return render(request, "star_results.html", context)
    context.update(recruitment_feed(member))
    return render(request, "star_map.html", context)


@member_only
@vary_on_headers("X-Requested-With")
def directory(request, member, open_search=False):
    context = people_view_context(request, member, "directory", open_search=open_search)
    attach_project_cards((row["person"] for row in context["matches"]), member)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return render(request, "directory_results.html", context)
    context.update(recruitment_feed(member))
    return render(request, "directory.html", context)


@member_only
def person(request, member, pk):
    profile = get_object_or_404(published_profiles(), pk=pk)
    attach_project_cards([profile], member)
    credits = {credit.project_id: credit for credit in profile.contributions.all()}
    works = [(project, credits.get(project.pk)) for project in profile.preview_projects]
    return render(request, "person.html", {"profile": profile, "works": works})


@member_only
@require_http_methods(["GET", "POST"])
def edit_profile(request, member):
    profile = Profile.objects.filter(member=member).first()
    form = ProfileForm(request.POST if request.method == "POST" else None, instance=profile,
                       member=member, import_source=request.GET.get("source"))
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            fields = ("name", "study_group", "desired_role", "opportunity", "github_url", "hh_url", "telegram_username")
            saved, _ = Profile.objects.update_or_create(
                member=member, defaults={field: form.cleaned_data[field] for field in fields if field in form.cleaned_data},
            )
            saved.skills.set(form.cleaned_data["skills"])
        if request.GET.get("section") == "experience":
            return redirect("add_job")
        if request.GET.get("section") == "projects":
            return redirect("projects:new")
        if request.GET.get("section") == "settings":
            messages.success(request, "Профиль сохранён.")
            return redirect(reverse("edit_profile", query={"section": "settings"}))
        role_id = request.GET.get("telegram_role", "")
        if role_id.isascii() and role_id.isdecimal() and len(role_id) <= 18:
            return redirect("projects:telegram_draft", opening_id=role_id)
        if profile is None:
            return redirect("add_project")
        return redirect("person", pk=saved.pk)
    connections = []
    for key, label in LinkedAccount.Provider.choices:
        field_name = form.link_fields[key]
        connections.append({
            "key": key, "label": label, "ready": configured(key), "account": form.linked_accounts.get(key),
            "connect": key + "_connect", "disconnect": key + "_disconnect", "visibility": key + "_visibility",
            "visible": getattr(member, "show_" + key), "manual_field": form[field_name] if field_name in form.fields else None,
        })
    return render(request, "edit.html", {
        "form": form, "title": "Настройки профиля", "profile": profile, "connections": connections, "account_tab": "profile",
        "editor_fields": [field for field in form if field.name not in form.link_fields.values()],
        "imported_fields": aggregate_fields(form.linked_accounts.values()),
        "intro": "По этим данным участники клуба смогут найти вас в каталоге.",
        "cancel_url": reverse("account_settings"),
    })


@member_only
@require_http_methods(["GET", "POST"])
def edit_project(request, member, pk=None):
    in_projects = request.resolver_match.namespace == "projects"
    profile = Profile.objects.filter(member=member).first()
    if not profile:
        if in_projects:
            messages.info(request, "Добавьте имя и группу, чтобы опубликовать проект.")
            return redirect(reverse("edit_profile") + "?section=projects")
        return redirect("edit_profile")
    project = get_object_or_404(Project, pk=pk, owner=profile) if pk else None
    initial = {}
    if project:
        initial["contribution"] = project.contributions.filter(profile=profile).values_list("text", flat=True).first() or ""
    form = ProjectForm(request.POST if request.method == "POST" else None, instance=project, initial=initial)
    # Older clients can still save the project without changing its recruitment.
    roles_submitted = request.method == "POST" and any(name.startswith("openings-") for name in request.POST)
    openings = OpeningFormSet(request.POST if roles_submitted else None, instance=form.instance, prefix="openings")
    if request.method == "POST" and form.is_valid() and (not roles_submitted or openings.is_valid()):
        with transaction.atomic():
            saved = form.save(commit=False)
            saved.owner = profile
            saved.save()
            if "technologies" in request.POST or "technologies_present" in request.POST:
                saved.technologies.set(form.cleaned_data["technologies"])
            if roles_submitted:
                openings.instance = saved
                openings.save()
            Contribution.objects.update_or_create(project=saved, profile=profile, defaults={"text": form.cleaned_data["contribution"]})
        if in_projects:
            return redirect("projects:detail", pk=saved.pk)
        return redirect("person", pk=profile.pk)
    cancel_url = reverse("person", args=[profile.pk])
    if in_projects:
        cancel_url = reverse("projects:detail", args=[pk]) if pk else reverse("projects:index")
    return render(request, "edit.html", {
        "form": form, "title": "Редактировать проект" if project else "Добавить проект",
        "intro": "Опишите проект, свой вклад и открытые роли в команде.",
        "cancel_url": cancel_url, "openings": openings,
    })
