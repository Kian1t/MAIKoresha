from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.vary import vary_on_headers
from django.views.decorators.http import require_GET, require_POST

from club.models import Contribution, Profile
from club.views import member_only
from .forms import TeamMemberForm
from .models import TeamOpening
from .recruitment import project_cards, published_projects, recruitment_feed
from .search import gallery_search


@member_only
def notices(request, member):
    return render(request, "projects/notices.html", {"member": member, "team_notices": recruitment_feed(member)})


@member_only
@vary_on_headers("X-Requested-With")
def gallery(request, member, mine=False):
    projects = project_cards(member).prefetch_related("technologies")
    if mine:
        projects = projects.filter(Q(owner__member=member) | Q(on_team=True))
    context = gallery_search(projects.order_by("-pk"), request.GET)
    context.update(mine=mine, member=member, gallery_url=reverse("projects:mine" if mine else "projects:index"))
    template = "projects/gallery.html"
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        template = "projects/gallery_results.html"
    return render(request, template, context)


@member_only
def detail(request, member, pk):
    credits = Contribution.objects.filter(
        profile__member__is_active=True, profile__member__user__is_active=True,
    ).select_related("profile")
    project = get_object_or_404(project_cards(member).prefetch_related(Prefetch("contributions", queryset=credits)), pk=pk)
    own = project.owner.member_id == member.pk
    return render(request, "projects/detail.html", {
        "project": project, "own": own, "member": member, "team_form": TeamMemberForm(project) if own else None,
    })


@member_only
@require_POST
def add_member(request, member, pk):
    with transaction.atomic():
        project = get_object_or_404(published_projects().select_for_update(), pk=pk, owner__member=member)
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
