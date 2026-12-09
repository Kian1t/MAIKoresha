from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.vary import vary_on_headers
from django.views.decorators.http import require_GET, require_POST, require_http_methods, require_safe

from club.models import Contribution, Membership, Profile
from club.demo_portfolio import ARCHIVE, COURSE, GRADUATE
from club.thumbnails import digest, private_webp
from club.views import member_only
from .covers import attach_cached_covers, cover_version, repository_thumbnail, request_repository_cover
from .forms import TeamMemberForm
from .models import ProjectCover, TeamOpening
from .recruitment import notice_roles, project_cards, published_projects, recruitment_feed
from .search import gallery_search


@member_only
@require_http_methods(["GET", "POST"])
def notices(request, member):
    if request.method == "POST":
        try:
            through = int(request.POST.get("through", ""))
        except ValueError:
            return HttpResponseBadRequest()
        if not 0 < through < 2**63:
            return HttpResponseBadRequest()
        # A stale tab can acknowledge only roles that existed in its snapshot.
        latest = notice_roles(member).filter(pk__lte=through).order_by("-pk").values_list("pk", flat=True).first()
        if latest:
            Membership.objects.filter(pk=member.pk, last_seen_opening_id__lt=latest).update(last_seen_opening_id=latest)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return HttpResponse(status=204)
        return redirect("home")
    return render(request, "projects/notices.html", recruitment_feed(member))


@member_only
@vary_on_headers("X-Requested-With")
def gallery(request, member, mine=False):
    projects = published_projects()
    if mine:
        projects = projects.filter(Q(owner__member=member) | Q(contributions__profile__member=member)).distinct()
    collection = request.GET.get("collection")
    if collection == "recruiting":
        projects = projects.filter(pk__in=TeamOpening.objects.filter(closed=False).values("project_id"))
    elif collection == "recent":
        now = timezone.now()
        projects = projects.filter(created_at__range=(now - timedelta(days=7), now))
    else:
        collection = ""
    fragment = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    context = gallery_search(projects, request.GET, include_choices=not fragment)
    page = context["projects"]
    if settings.DEMO_MODE:
        graduate_id = Profile.objects.filter(member__user__username=GRADUATE).values_list("pk", flat=True).first()
        for project in page:
            project.public_portfolio = project.owner_id == graduate_id and project.title in (COURSE, ARCHIVE)
            project.archived_portfolio = project.public_portfolio and project.title == ARCHIVE
    attach_cached_covers(page)
    if not (fragment or mine or collection or context["search_open"] or request.GET.get("before")):
        context["spotlight"] = next((project for project in page if project.cover_url), page[0] if page else None)
    context.update(mine=mine, member=member, collection=collection,
                   gallery_url=reverse("projects:mine" if mine else "projects:index"))
    template = "projects/gallery.html"
    if fragment:
        template = "projects/gallery_results.html"
    return render(request, template, context)


@member_only(image=True)
@require_safe
def cover(request, member, pk, version):
    project = get_object_or_404(published_projects(), pk=pk)
    if hasattr(project, "cover") and project.cover.digest == version:
        return private_webp(request, version, lambda: ProjectCover.objects.filter(
            project_id=pk, digest=version).values_list("image", flat=True).first())
    if not hasattr(project, "cover") and project.repository and cover_version(project.repository) == version:
        data = repository_thumbnail(project.repository, existing_only=True)
        if data:
            return private_webp(request, digest(data), data)
        return HttpResponse(status=404)
    raise Http404


@member_only
@require_POST
def refresh_cover(request, member, pk):
    project = get_object_or_404(published_projects(), pk=pk, owner__member=member)
    if not hasattr(project, "cover") and project.repository:
        request_repository_cover(project.repository, refresh=True)
    return redirect("projects:detail", pk=pk)


@member_only
@vary_on_headers("X-Requested-With")
def detail(request, member, pk):
    edit_team = request.GET.get("team") == "1"
    if edit_team and request.headers.get("X-Requested-With") == "XMLHttpRequest":
        project = get_object_or_404(published_projects(), pk=pk, owner__member=member)
        return render(request, "projects/team_form.html", {"project": project, "team_form": TeamMemberForm(project)})
    credits = Contribution.objects.filter(
        profile__member__is_active=True, profile__member__user__is_active=True,
    ).select_related("profile")
    project = get_object_or_404(project_cards(member).prefetch_related(Prefetch("contributions", queryset=credits)), pk=pk)
    own = project.owner.member_id == member.pk
    public_portfolio = (settings.DEMO_MODE and project.title in (COURSE, ARCHIVE)
                        and project.owner.member.user.username == GRADUATE)
    return render(request, "projects/detail.html", {
        "public_portfolio": public_portfolio, "archived_portfolio": public_portfolio and project.title == ARCHIVE,
        "project": project, "own": own, "member": member, "team_form": TeamMemberForm(project) if own and edit_team else None,
    })


@member_only
@require_POST
def add_member(request, member, pk):
    with transaction.atomic():
        project = get_object_or_404(published_projects().select_for_update(of=("self",)), pk=pk, owner__member=member)
        form = TeamMemberForm(project, request.POST)
        if form.is_valid():
            _, created = Contribution.objects.get_or_create(project=project, profile=form.cleaned_data["profile"],
                                                            defaults={"role": form.cleaned_data["role"], "text": ""})
            messages.success(request, "Участник добавлен в команду." if created else "Участник уже в команде.")
        else:
            messages.error(request, "Выберите участника клуба и укажите роль длиной до 100 символов.")
    return redirect("projects:detail", pk=pk)


@member_only
@require_GET
def telegram_draft(request, member, opening_id):
    opening = get_object_or_404(TeamOpening.objects.select_related("project__owner__member"),
                                pk=opening_id, project__in=published_projects())
    project = opening.project
    if opening.closed:
        messages.info(request, "Набор на эту роль завершён.")
    elif project.owner.member_id == member.pk or project.contributions.filter(profile__member=member).exists():
        messages.info(request, "Вы уже в команде этого проекта.")
    elif not project.owner.telegram_url:
        messages.info(request, "Автор пока не открыл Telegram для связи.")
    else:
        profile = Profile.objects.filter(member=member).first()
        if not profile:
            messages.info(request, "Заполните профиль, чтобы добавить ссылку на него в сообщение.")
            return redirect(reverse("edit_profile") + "?" + urlencode({"telegram_role": opening.pk}))
        profile_path = reverse("person", args=[profile.pk])
        profile_url = settings.CLUB_PUBLIC_URL + profile_path if settings.CLUB_PUBLIC_URL else request.build_absolute_uri(profile_path)
        matches = opening.skills.filter(profile=profile).order_by("name").values_list("name", flat=True)
        skills = ", ".join(matches)
        offer = f"Могу взять задачи, где пригодятся {skills}." if skills else "Давай обсудим, что я могу сделать для команды?"
        draft = (f"Привет! Хочу поучаствовать в проекте «{project.title}». Меня интересует роль «{opening.role}».\n"
                 f"{offer}\nВот мой профиль в МАИ Кореша — {profile_url}")
        return redirect(project.owner.telegram_url + "?" + urlencode({"text": draft}))
    return redirect("projects:detail", pk=project.pk)
