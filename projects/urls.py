from django.urls import path

from club.views import edit_project
from . import views

app_name = "projects"

urlpatterns = [
    path("", views.gallery, name="index"),
    path("mine/", views.gallery, {"mine": True}, name="mine"),
    path("notices/", views.notices, name="notices"),
    path("new/", edit_project, name="new"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/cover/<slug:version>.webp", views.cover, name="cover"),
    path("<int:pk>/cover/refresh/", views.refresh_cover, name="refresh_cover"),
    path("<int:pk>/edit/", edit_project, name="edit"),
    path("roles/<int:opening_id>/telegram/", views.telegram_draft, name="telegram_draft"),
    path("<int:pk>/team/add/", views.add_member, name="add_member"),
]
